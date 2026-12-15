"""One isolated Codex CLI invocation per job. No shell command interpolation."""
import asyncio
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from dispatcher import WorkerError
from ledger import decode, digest, encode, require
from protocol import prompt


def parse_events(raw):
    final, thread, usage = None, None, None
    started, warnings = False, 0
    for line in raw.splitlines():
        if not line.strip():
            continue
        item = decode(line)
        event = item.get("type")
        if event == "thread.started":
            thread = item.get("thread_id")
        if event == "turn.started":
            started = True
        if event == "item.completed":
            data = item["item"]
            if data["type"] == "error" and not started:
                warnings += 1
                continue
            if data["type"] == "agent_message":
                final = data["text"]
            elif data["type"] != "reasoning":
                raise WorkerError("unexpected tool or side action", unknown=True)
        if event == "turn.completed":
            usage = item.get("usage", {})
        if event == "turn.failed":
            raise WorkerError("Codex turn failed", unknown=True)
    if not final or not thread or usage is None:
        raise WorkerError("missing final Codex events", unknown=True)
    receipt = {"context": digest(thread), "provider": "codex", "startup_warnings": warnings}
    fields = ("input_tokens", "cached_input_tokens", "output_tokens")
    for key in fields:
        if type(usage.get(key)) is int and usage[key] >= 0:
            receipt[key] = usage[key]
    if "input_tokens" in receipt and "output_tokens" in receipt:
        receipt["tokens"] = receipt["input_tokens"] + receipt["output_tokens"]
    try:
        return decode(final), receipt
    except ValueError as exc:
        raise WorkerError("invalid JSON answer", receipt=receipt) from exc


class Codex:
    name = "codex"

    def __init__(self, model=None):
        self.model = model
        self.command = shutil.which("codex")
        require(self.command, "Codex CLI not found")
        if os.name == "nt":
            require(self.command.lower().endswith(".exe"), "use a native codex.exe on Windows")

    async def complete(self, packet):
        body = prompt(packet).encode()
        with tempfile.TemporaryDirectory(prefix="research-worker-") as temp:
            schema = Path(temp) / "answer.json"
            schema.write_text(encode(packet["schema"]), encoding="utf-8")
            argv = [self.command, "exec", "--ephemeral", "--skip-git-repo-check", "--json",
                    "--ignore-user-config",
                    "--sandbox", "read-only", "--disable", "shell_tool", "--disable", "apps",
                    "--disable", "multi_agent", "-c", 'web_search="disabled"',
                    "--output-schema", str(schema)]
            if self.model:
                argv.extend(["--model", self.model])
            proc = await asyncio.create_subprocess_exec(
                *argv, "-", cwd=temp, stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
            try:
                out, _ = await proc.communicate(body)
            finally:
                if proc.returncode is None:
                    proc.kill()
                    await proc.wait()
            if proc.returncode:
                raise WorkerError(f"Codex CLI exited {proc.returncode}", unknown=True)
            result, receipt = parse_events(out)
            receipt["requested_model"] = self.model
            return result, receipt
