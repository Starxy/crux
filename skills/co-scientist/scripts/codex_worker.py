"""One Codex CLI conversation per job in the researcher's project."""
import asyncio
import json
import os
import shutil
import subprocess
import tempfile
from collections import Counter
from pathlib import Path

from dispatcher import WorkerError
from ledger import decode, digest, encode, require
from protocol import prompt


def decode_event(line):
    # Some CLI versions flatten both a transport id and a search id onto the same item.
    # Neither is consumed. Keep answers, evidence, status and all other JSON fields strict.
    repaired = []

    def pairs(entries):
        record = dict(entries)
        if len(record) != len(entries):
            ids = [value for key, value in entries if key == "id"]
            require(record.get("type") == "web_search" and len(ids) == 2
                    and len(entries) == len(record) + 1
                    and all(value is None or isinstance(value, str) for value in ids),
                    "ambiguous event")
            del record["id"]
            repaired.append(record)
        return record

    def invalid(_):
        raise ValueError("nonfinite value")

    try:
        event = json.loads(line, object_pairs_hook=pairs, parse_constant=invalid)
        require(isinstance(event, dict) and isinstance(event.get("type"), str), "invalid event")
        if repaired:
            require(len(repaired) == 1 and event.get("item") is repaired[0]
                    and event["type"] in {"item.started", "item.updated", "item.completed"},
                    "ambiguous event")
        return event
    except (ValueError, TypeError) as exc:
        raise WorkerError("invalid Codex event envelope", unknown=True) from exc


def parse_events(raw, *, exit_code=0):
    """Collect measured costs even when the result cannot be accepted."""
    final, thread, usage = None, None, None
    started, warnings = False, 0
    tools, failures = Counter(), Counter()
    problem = f"Codex CLI exited {exit_code}" if exit_code else None
    for line in raw.splitlines():
        if not line.strip():
            continue
        try:
            item = decode_event(line)
        except WorkerError:
            problem = problem or "invalid Codex event envelope"
            break
        event = item["type"]
        if event == "thread.started":
            thread = item.get("thread_id")
        elif event == "turn.started":
            started = True
        elif event == "item.completed":
            data = item.get("item")
            if not isinstance(data, dict) or not isinstance(data.get("type"), str):
                problem = problem or "invalid Codex event envelope"
                break
            kind = data["type"]
            if kind == "error":
                if started:
                    problem = problem or "Codex task error"
                else:
                    warnings += 1
            elif kind == "agent_message":
                final = data.get("text")
            elif kind not in {"reasoning", "todo_list", "plan_update"}:
                # JSONL item types evolve. Keep counts only, never commands or tool payloads.
                tools[kind] += 1
                if (data.get("status") in ("failed", "declined", "cancelled", "canceled")
                        or data.get("error") or data.get("exit_code") not in (None, 0)):
                    failures[kind] += 1
        elif event in {"turn.completed", "turn.failed"}:
            if event == "turn.failed":
                problem = problem or "Codex turn failed"
            usage = item.get("usage", {})
    receipt = dict(provider="codex", startup_warnings=warnings)
    if isinstance(thread, str) and thread:
        receipt["context"] = digest(thread)
    if started or tools or usage is not None:
        receipt.update(tools=dict(tools), tool_failures=dict(failures))
    if isinstance(usage, dict):
        for key in ("input_tokens", "cached_input_tokens", "output_tokens"):
            if type(usage.get(key)) is int and 0 <= usage[key] < 10**12:
                receipt[key] = usage[key]
        if "input_tokens" in receipt and "output_tokens" in receipt:
            total = receipt["input_tokens"] + receipt["output_tokens"]
            if total < 10**12:
                receipt["tokens"] = total
    if (problem or "context" not in receipt or not isinstance(final, str) or not final
            or not isinstance(usage, dict)):
        receipt["partial"] = True
        raise WorkerError(problem or "missing final Codex events", unknown=True, receipt=receipt)
    try:
        return decode(final), receipt
    except ValueError as exc:
        raise WorkerError("invalid JSON answer", receipt=receipt) from exc


class Codex:
    name = "codex"

    def __init__(self, model=None, *, project=None, profile=None, prefer_mxc=False):
        self.prefer_mxc = prefer_mxc
        self.model, self.profile = model, profile
        self.project = Path(project or Path.cwd()).resolve(strict=True)
        require(self.project.is_dir(), "project must be a directory")
        self.command = shutil.which("codex")
        require(self.command, "Codex CLI not found")
        if os.name == "nt":
            require(self.command.lower().endswith(".exe"), "use a native codex.exe on Windows")

    def options(self):
        args = ["--profile", self.profile] if self.profile else []
        if self.prefer_mxc:
            args.extend(["-c", "features.prefer_mxc=true"])
        return args

    def check_shell(self, platform=os.name):
        """Opt-in, read-only Windows startup check. Never change the saved sandbox or approval mode."""
        require(platform == "nt", "this shell diagnostic is specific to Windows")
        shell = shutil.which("powershell.exe")
        if not shell:
            return dict(default=None, prefer_mxc=None)

        def probe(settings):
            command = [self.command, *settings, "sandbox", "--include-managed-config",
                       "--permission-profile", ":read-only", "--", shell, "-NoProfile",
                       "-NonInteractive", "-Command", "Write-Output CRUX_OK"]
            try:
                proc = subprocess.run(command, cwd=self.project, capture_output=True, timeout=30,
                                      creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                return proc.returncode == 0 and b"CRUX_OK" in proc.stdout.splitlines()
            except (OSError, subprocess.TimeoutExpired):
                return False

        base = ["--profile", self.profile] if self.profile else []
        default = probe(base)
        return dict(default=default, prefer_mxc=None if default else
                    probe([*base, "-c", "features.prefer_mxc=true"]))

    async def complete(self, packet):
        body = prompt(packet).encode()
        with tempfile.TemporaryDirectory(prefix="research-worker-") as temp:
            schema = Path(temp) / "answer.json"
            schema.write_text(encode(packet["schema"]), encoding="utf-8")
            argv = [self.command, "exec", "--skip-git-repo-check", "--json",
                    "--output-schema", str(schema)]
            argv.extend(self.options())
            if self.model:
                argv.extend(["--model", self.model])
            proc = await asyncio.create_subprocess_exec(
                *argv, "-", cwd=self.project, stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
            try:
                out, _ = await proc.communicate(body)
            finally:
                if proc.returncode is None:
                    proc.kill()
                    await proc.wait()
            try:
                result, receipt = parse_events(out, exit_code=proc.returncode)
            except WorkerError as exc:
                if exc.receipt is not None:
                    exc.receipt["requested_model"] = self.model
                raise
            receipt["requested_model"] = self.model
            return result, receipt
