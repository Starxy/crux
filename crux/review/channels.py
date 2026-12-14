"""One fresh child per review. Only final, user-visible output may become an answer."""

import asyncio
import contextlib
import os
import re
import shutil
import signal
import subprocess
import tempfile
from pathlib import Path

from .contracts import ANSWER_LIMIT, Invalid, compact, parse, read, require, string, write

STDOUT_LIMIT = 4 * 1024 * 1024
STDERR_LIMIT = 512 * 1024
SCHEMA_NAME = "review.schema.json"


class UnknownOutcome(Invalid):
    """A transport ended without enough evidence that the remote task stopped."""


def command(target, transport):
    if target == "codex":
        require(transport == "cli", "Codex requires CLI transport")
        return ["codex", "exec", "--sandbox", "read-only", "--ephemeral",
                "--ignore-user-config", "-c", 'approval_policy="never"', "-c", 'web_search="disabled"',
                "--enable", "skip_host_skill_discovery", "--disable", "apps",
                "--disable", "shell_tool", "--disable", "multi_agent", "--disable", "multi_agent_v2",
                "--json", "--output-schema", SCHEMA_NAME, "-o", "review.json", "-"]
    require(target == "antigravity", "unknown reviewer")
    if transport == "acp":
        return ["agy", "acp", "--process-per-session", "--disable-telemetry",
                "--include-default-customizations=false", "--sandbox"]
    require(transport == "cli", "unknown transport")
    return ["agy", "--input-format", "stream-json", "--output-format", "stream-json",
            "--json-schema", SCHEMA_NAME, "--disable-slash-commands", "--sandbox", "--settings",
            compact({"agentMode": "", "toolPermission": "strict", "allowNonWorkspaceAccess": False})]


def executable(name):
    path = shutil.which(name + (".exe" if os.name == "nt" else ""))
    return str(Path(path).resolve()) if path else None


def child_env():
    # The official clients use their normal local sign-in. Do not forward arbitrary
    # project variables, secrets, custom providers, shell startup or Git overrides.
    allowed = ("PATH", "PATHEXT", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC",
               "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMDATA", "PROCESSOR_ARCHITECTURE",
               "USERPROFILE", "APPDATA", "LOCALAPPDATA", "HOME", "TMP", "TEMP", "TMPDIR",
               "USERNAME", "HOMEDRIVE", "HOMEPATH", "LANG", "LC_ALL", "XDG_CONFIG_HOME",
               "XDG_DATA_HOME", "CODEX_HOME", "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "ALL_PROXY",
               "http_proxy", "https_proxy", "no_proxy", "all_proxy")
    return {key: os.environ[key] for key in allowed if key in os.environ}


def usage(receipt, value):
    if isinstance(value, dict):
        stats = {k: n for k, n in value.items() if re.fullmatch(r"[a-zA-Z_]{1,50}", k)
                 and type(n) is int and n >= 0}
        if stats:
            receipt["usage"] = stats


def label(value):
    """Keep protocol identifiers in diagnostics, never text, arguments or thought tokens."""
    return value if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", value) else "unknown"


def error_category(value):
    # Map provider diagnostics to a fixed vocabulary, without storing raw logs.
    text = str(value).lower()
    for group, keys in (
        ("unsupported_location", ("user location is not supported", "unsupported country")),
        ("authentication", ("unauthenticated", "unauthorized", "auth_required", "login required")),
        ("quota", ("quota", "resource_exhausted", "too many requests", "rate limit")),
        ("unavailable", ("unavailable", "overloaded", "capacity")),
        ("timeout", ("deadline", "timeout", "timed out")),
        ("network", ("connection", "connectex", "tls handshake", "proxyconnect", "tcp ")),
        ("contract", ("schema", "structured output")),
        ("permission", ("permission denied", "forbidden")),
    ):
        if any(key in text for key in keys):
            return group
    return "other"


class Pipe:
    def __init__(self, process, receipt):
        self.process = process
        self.receipt = receipt
        self.size = 0

    async def send(self, message):
        data = message if isinstance(message, str) else compact(message)
        self.process.stdin.write((data + "\n").encode("utf-8"))
        await self.process.stdin.drain()

    async def receive(self):
        try:
            line = await self.process.stdout.readline()
        except ValueError as exc:
            raise Invalid("oversized event") from exc
        if not line:
            return None
        self.size += len(line)
        require(self.size <= STDOUT_LIMIT, "oversized stream")
        event = parse(line)
        require(isinstance(event, dict), "expected an event object")
        if event.get("error"):
            self.receipt["provider_error"] = error_category(event["error"])
        return event

    async def drain_errors(self):
        # Never persist arbitrary stderr or thought content.
        size, tail = 0, b""
        while chunk := await self.process.stderr.read(8192):
            size += len(chunk)
            self.receipt["stderr_bytes"] = size
            if size > STDERR_LIMIT:
                raise Invalid("oversized error stream")
            text = tail + chunk.lower()
            category = error_category(text)
            if category != "other":
                self.receipt["diagnostic"] = category
            if re.search(rb"permission denied|access denied|tool (?:denied|rejected)|"
                         rb"approval required|permission_denied|unauthori[zs]ed", text):
                raise Invalid("permission failure on error stream")
            tail = text[-64:]


def verify_event(event):
    require(isinstance(event, dict) and not event.get("error") and not event.get("is_error"),
            "provider error")
    require(not any(event.get(k) for k in ("tool_name", "tool_info", "subagent_info",
                                            "tool_calls", "permission_denials")),
            "tool use or extra delegation")


async def codex_cli(pipe, prompt, root):
    await pipe.send(prompt)
    pipe.process.stdin.close()
    state, final = "thread", None
    while (event := await pipe.receive()) is not None:
        verify_event(event)
        kind = event.get("type")
        if state != "thread" and "thread_id" in event:
            require(event["thread_id"] == pipe.receipt["session"], "wrong Codex session")
        if state == "thread" and kind == "thread.started":
            pipe.receipt["session"] = string(event.get("thread_id"), "thread id")
            state = "turn"
        elif state == "turn" and kind == "item.completed":
            # Codex 0.174.0 emits this startup diagnostic as an error item.
            # Retain the warning without accepting operational errors as success.
            item = event.get("item")
            verify_event(item)
            warning = "Under-development features enabled: skip_host_skill_discovery."
            require(item.get("type") == "error" and str(item.get("message")).startswith(warning)
                    and "warning" not in pipe.receipt, "unexpected Codex startup event")
            pipe.receipt["warning"] = warning
        elif state == "turn" and kind == "turn.started":
            state = "active"
        elif state == "active" and kind in ("item.started", "item.updated", "item.completed"):
            item = event.get("item")
            verify_event(item)
            require(item.get("type") in ("agent_message", "reasoning"), "unexpected Codex action")
            if kind == "item.completed" and item["type"] == "agent_message":
                final = string(item.get("text"), "Codex message")
        elif state == "active" and kind == "turn.completed":
            usage(pipe.receipt, event.get("usage"))
            state = "done"
        else:
            raise Invalid("invalid Codex turn, duplicate event or failure")
    if state != "done":
        raise UnknownOutcome("no Codex terminal event")
    require(final is not None, "missing Codex message")
    path = root / "review.json"
    require(path.is_file() and not path.is_symlink(), "missing Codex final output")
    answer = read(path, ANSWER_LIMIT)
    require(answer == parse(final), "Codex final file differs from last message")
    return answer


def antigravity_step(data, receipt):
    """Record progress only. The final result still requires a separate event."""
    step, state = data.get("step_type"), data.get("state")
    stage = label(step) + "." + label(state)
    steps = receipt.setdefault("steps", {})
    steps[stage] = steps.get(stage, 0) + 1
    if step in ("user_input", "agent_response", "checkpoint") and state in ("ACTIVE", "DONE"):
        return
    # agy 1.5.20 can emit this marker before a structured result.
    if step == "finish" and state == "DONE":
        return
    receipt["diagnostic"] = error_category(data)
    if step == "error_message":
        raise Invalid("Antigravity service error: " + receipt["diagnostic"])
    raise Invalid("unexpected Antigravity action or failure")


async def antigravity_cli(pipe, prompt):
    await pipe.send({"event": "user", "message": {"content": prompt}})
    pipe.process.stdin.close()
    return await antigravity_result(pipe)


async def antigravity_result(pipe):
    session, answer = None, None
    while (event := await pipe.receive()) is not None:
        verify_event(event)
        kind = event.get("event")
        require(kind in ("init", "step_update", "result") and answer is None,
                "unexpected or repeated Antigravity event")
        data = event.get(kind)
        if isinstance(data, dict) and data.get("error"):
            pipe.receipt["provider_error"] = error_category(data["error"])
        if kind == "step_update" and isinstance(data, dict):
            antigravity_step(data, pipe.receipt)
        verify_event(data)
        if kind == "init":
            pipe.receipt["permission_mode"] = data.get("permission_mode")
            require(session is None and data.get("permission_mode") == "strict",
                    "unsafe permission mode or repeated init")
            session = string(event.get("conversation_id"), "conversation id")
            pipe.receipt["session"] = session
            if isinstance(data.get("model"), str):
                pipe.receipt["reported_model"] = data["model"]
            continue
        require(session and data.get("conversation_id") == session, "wrong Antigravity session")
        if kind == "result":
            require(data.get("status") == "SUCCESS" and isinstance(data.get("structured_output"), dict),
                    "missing successful structured result")
            answer = data["structured_output"]
            usage(pipe.receipt, data.get("usage"))
    if answer is None:
        raise UnknownOutcome("no Antigravity terminal event")
    return answer


async def deny_permission(pipe, event, *, cancelling=False):
    params = event.get("params")
    require(isinstance(params, dict) and "id" in event, "invalid ACP permission request")
    outcome = {"outcome": "cancelled"}
    options = params.get("options")
    if (not cancelling and isinstance(options, list) and pipe.receipt.get("session")
            and params.get("sessionId") == pipe.receipt["session"]):
        for option in options:
            if (isinstance(option, dict) and option.get("kind") == "reject_once"
                    and isinstance(option.get("optionId"), str)):
                outcome = {"outcome": "selected", "optionId": option["optionId"]}
                break
    pipe.receipt["permission"] = "cancelled" if outcome["outcome"] == "cancelled" else "reject_once"
    await pipe.send({"jsonrpc": "2.0", "id": event["id"], "result": {"outcome": outcome}})


async def request(pipe, seq, method, params, chunks=None):
    await pipe.send({"jsonrpc": "2.0", "id": seq, "method": method, "params": params})
    while True:
        event = await pipe.receive()
        if event is None:
            raise UnknownOutcome("lost ACP connection")
        require(event.get("jsonrpc") == "2.0", "invalid ACP version")
        if event.get("method") == "session/request_permission":
            await deny_permission(pipe, event)
            raise Invalid("ACP requested extra permission")
        if "method" not in event:
            require(type(event.get("id")) is int and event["id"] == seq, "unexpected ACP response id")
            require("error" not in event and isinstance(event.get("result"), dict),
                    f"ACP {method} error")
            return event["result"]
        require(event["method"] == "session/update" and "id" not in event, "unexpected ACP request")
        notice = event.get("params")
        require(isinstance(notice, dict) and pipe.receipt.get("session")
                and notice.get("sessionId") == pipe.receipt["session"], "wrong ACP session")
        update = notice.get("update")
        verify_event(update)
        kind = update.get("sessionUpdate")
        steps = pipe.receipt.setdefault("steps", {})
        steps[label(kind)] = steps.get(label(kind), 0) + 1
        if kind == "agent_message_chunk":
            content = update.get("content")
            require(chunks is not None and isinstance(content, dict)
                    and content.get("type") == "text" and isinstance(content.get("text"), str),
                    "invalid ACP message")
            chunks.append(content["text"])
        elif kind == "usage_update":
            usage(pipe.receipt, update)
        else:
            require(kind in ("agent_thought_chunk", "available_commands_update", "config_option_update",
                             "session_info_update", "current_mode_update", "user_message_chunk"),
                    "unexpected ACP action or delegation")


async def cancel_turn(pipe, session):
    pipe.receipt["cancellation"] = "unknown"
    with contextlib.suppress(TimeoutError, Invalid, OSError):
        async with asyncio.timeout(1.5):
            await pipe.send({"jsonrpc": "2.0", "method": "session/cancel", "params": session})
            while (event := await pipe.receive()) is not None:
                if event.get("method") == "session/request_permission":
                    await deny_permission(pipe, event, cancelling=True)
                elif event.get("id") == 3 and isinstance(event.get("result"), dict):
                    if event["result"].get("stopReason") == "cancelled":
                        pipe.receipt["cancellation"] = "confirmed"
                    break


async def antigravity_acp(pipe, prompt, root):
    init = await request(pipe, 1, "initialize", {
        "protocolVersion": 1, "clientCapabilities": {},
        "clientInfo": {"name": "crux", "version": "1"},
    })
    caps = init.get("agentCapabilities", {})
    require(type(init.get("protocolVersion")) is int and init["protocolVersion"] == 1
            and isinstance(caps, dict), "incompatible ACP initialization")
    session_caps = caps.get("sessionCapabilities", {})
    require(isinstance(session_caps, dict), "invalid ACP session capabilities")
    pipe.receipt["session_capabilities"] = sorted(session_caps)
    created = await request(pipe, 2, "session/new", {"cwd": str(root), "mcpServers": []})
    sid = string(created.get("sessionId"), "ACP session id")
    pipe.receipt["session"] = sid
    session = {"sessionId": sid}
    models = created.get("models")
    if isinstance(models, dict):
        pipe.receipt["reported_model"] = models.get("currentModelId")
    modes = created.get("modes")
    if isinstance(modes, dict) and modes.get("currentModeId") != "default":
        await request(pipe, 5, "session/set_mode", {**session, "modeId": "default"})
    chunks = []
    try:
        result = await request(pipe, 3, "session/prompt", {
            **session, "prompt": [{"type": "text", "text": prompt}]}, chunks)
    except (asyncio.CancelledError, Invalid):
        await cancel_turn(pipe, session)
        raise
    require(result.get("stopReason") == "end_turn", "incomplete ACP turn")
    usage(pipe.receipt, result.get("usage"))
    if isinstance(session_caps.get("close"), dict):
        await request(pipe, 4, "session/close", session)
    pipe.process.stdin.close()
    require(await pipe.receive() is None, "extra ACP event after completion")
    text = "".join(chunks).strip()
    try:
        return parse(text)
    except Invalid:
        pipe.receipt["response_category"] = error_category(text)
        pipe.receipt["characters"] = len(text)
        pipe.receipt["fenced"] = text.startswith("```")
        if pipe.receipt["response_category"] != "other":
            raise Invalid("ACP returned a service error: " + pipe.receipt["response_category"]) from None
        raise


async def stop_child(process):
    if process.returncode is not None:
        return
    if os.name == "nt":
        with contextlib.suppress(OSError, subprocess.TimeoutExpired):
            taskkill = Path(os.environ["SYSTEMROOT"]) / "System32" / "taskkill.exe"
            subprocess.run([str(taskkill), "/PID", str(process.pid), "/T", "/F"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           creationflags=subprocess.CREATE_NO_WINDOW, timeout=3)
    else:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
    with contextlib.suppress(ProcessLookupError):
        process.kill()
    with contextlib.suppress(TimeoutError):
        await asyncio.wait_for(process.wait(), 2)


async def exchange(plan, root, receipt):
    target, transport = plan["target"], plan["transport"]
    env = child_env()
    options = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {
        "start_new_session": True}
    if target == "codex":
        git = executable("git")
        require(git, "Git is required for a temporary Codex project")
        setup = await asyncio.create_subprocess_exec(
            git, "init", "--quiet", "--template=", cwd=root,
            env={**env, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull},
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **options)
        try:
            require(await setup.wait() == 0, "temporary Git initialization failed")
        finally:
            await stop_child(setup)
    if transport == "cli":
        write(root / SCHEMA_NAME, plan["schema"])
    process = await asyncio.create_subprocess_exec(
        plan["executable"], *plan["argv"][1:], cwd=root, env=env, limit=1024 * 1024,
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE, **options)
    pipe = Pipe(process, receipt)
    if target == "codex":
        turn = codex_cli(pipe, plan["prompt"], root)
    elif transport == "acp":
        turn = antigravity_acp(pipe, plan["prompt"], root)
    else:
        turn = antigravity_cli(pipe, plan["prompt"])
    tasks = [asyncio.create_task(coro) for coro in (turn, pipe.drain_errors(), process.wait())]
    try:
        answer, _, status = await asyncio.gather(*tasks)
        require(status == 0, "review process exited unsuccessfully")
        return answer
    finally:
        for task in tasks:
            # A deadline cancels gather and its children. A second cancellation
            # would interrupt ACP while it waits for the cancellation receipt.
            if not task.done() and not task.cancelling():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await stop_child(process)
        receipt["exit_code"] = process.returncode


async def execute(plan, receipt):
    require(plan["executable"], "review executable not found on PATH")
    with tempfile.TemporaryDirectory(prefix="crux-review-") as directory:
        async with asyncio.timeout(plan["timeout_seconds"]):
            return await exchange(plan, Path(directory).resolve(), receipt)
