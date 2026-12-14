"""One independent request per task. The model cannot enqueue work or run tools."""
import asyncio
import getpass
import http.client
import os
import re
import urllib.error
import urllib.request
import warnings
from dataclasses import dataclass, field
from typing import Protocol

from .review import channels
from .review.contracts import Invalid, compact, parse

TERRA = "gpt-6.1-terra"
API_URL = "https://api.openai.com/v1/responses"
LIMIT = 2 * 1024 * 1024


def _type(value):
    if isinstance(value, tuple):
        return {"type": "string", "enum": list(value)}
    if isinstance(value, list):
        return {"type": "array", "items": _type(value[0])}
    if isinstance(value, dict):
        return value
    return {"type": {str: "string", int: "integer", bool: "boolean"}[value]}


def schema(**fields):
    return {"type": "object", "properties": {k: _type(v) for k, v in fields.items()},
            "required": list(fields), "additionalProperties": False}


def check(spec, value):
    """Check the same constrained schema subset on both transports, including enums."""
    name = spec["type"]
    if type(value) is not {"object": dict, "array": list, "integer": int,
                           "string": str, "boolean": bool}[name]:
        raise Invalid("wrong output type")
    if "enum" in spec and value not in spec["enum"]:
        raise Invalid("unknown choice")
    if name == "object":
        if set(value) != set(spec["properties"]):
            raise Invalid("missing or extra output field")
        for key, sub in spec["properties"].items():
            check(sub, value[key])
    elif name == "array":
        for item in value:
            check(spec["items"], item)
    elif name == "string" and ("\x00" in value or not value.strip()):
        raise Invalid("empty or invalid text")


@dataclass(frozen=True)
class Call:
    name: str
    prompt: str
    schema: dict
    max_output: int = 1200
    effort: str = "none"
    templates: tuple[str, ...] = ()

    def reservation(self):
        # Conservative allowance including schema and framing, not a tokenizer.
        return len((self.prompt + compact(self.schema)).encode()) + self.max_output + 512


@dataclass(frozen=True)
class Reply:
    answer: dict
    model: str | None = None
    usage: dict = field(default_factory=dict)
    response_id: str | None = None


class ProviderError(Exception):
    """Fixed error categories only. Never include upstream bodies, credentials or stderr."""
    def __init__(self, category, *, uncertain=False, usage=None):
        super().__init__(category)
        self.category = category
        self.uncertain = uncertain
        self.usage = usage or {}


class Provider(Protocol):
    async def complete(self, call: Call) -> Reply: ...


def openai_body(call):
    return {
        "model": TERRA, "input": call.prompt, "store": False,
        "max_output_tokens": call.max_output, "reasoning": {"effort": call.effort},
        "text": {"format": {"type": "json_schema", "name": call.name,
                            "strict": True, "schema": call.schema}},
    }


def tokens(raw):
    keys = ("input_tokens", "output_tokens", "cached_input_tokens", "total_tokens")
    if not isinstance(raw, dict):
        return {}
    out = {k: raw[k] for k in keys if type(raw.get(k)) is int and raw[k] >= 0}
    if "input_tokens" in out and "output_tokens" in out:
        out["total_tokens"] = max(out.get("total_tokens", 0), out["input_tokens"] + out["output_tokens"])
    return out


def decode_response(data, call):
    used = {}
    try:
        used = tokens(data.get("usage"))
        if (data.get("status") == "incomplete" and not data.get("error") and
                (data.get("incomplete_details") or {}).get("reason") == "max_output_tokens"):
            raise ProviderError("output_limit", usage=used)
        if data.get("status") != "completed" or data.get("error"):
            raise ProviderError("incomplete", usage=used)
        if data.get("model") != TERRA:
            raise ProviderError("model_mismatch", usage=used)
        messages = [part for part in data["output"] if part["type"] != "reasoning"]
        message, = messages
        part, = message["content"]
        if (message["type"] != "message" or message["role"] != "assistant"
                or message.get("status", "completed") != "completed" or part["type"] != "output_text"):
            raise ProviderError("refusal_or_action", usage=used)
        answer = parse(part["text"])
        check(call.schema, answer)
        return Reply(answer, data.get("model"), used, data.get("id"))
    except (KeyError, ValueError, TypeError, AttributeError) as exc:
        raise ProviderError("contract", usage=used) from exc


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def interactive_input():
    import sys
    if sys.stdin is None or not sys.stdin.isatty():
        return False
    if os.name == "nt":
        # The Windows NUL device can pass isatty but has no console input buffer.
        import ctypes
        import msvcrt
        if sys.stdin is not sys.__stdin__:
            return False
        try:
            handle = ctypes.c_void_p(msvcrt.get_osfhandle(sys.stdin.fileno()))
            mode = ctypes.c_ulong()
            return bool(ctypes.windll.kernel32.GetConsoleMode(handle,ctypes.byref(mode)))
        except (OSError, ValueError):
            return False
    return True


class OpenAI:
    """Standard OpenAI Responses API, fixed HTTPS origin, no automatic retries."""
    def __init__(self, key=None, timeout=90):
        self._key = key or os.environ.get("OPENAI_API_KEY")
        if not self._key:
            raise ValueError("Provide OPENAI_API_KEY or use --ask-key")
        self.timeout = timeout

    @classmethod
    def prompt(cls, timeout):
        if not interactive_input():
            raise ValueError("--ask-key requires an interactive terminal")
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("error", getpass.GetPassWarning)
                key = getpass.getpass("OpenAI API key (hidden): ").strip()
        except (getpass.GetPassWarning, EOFError):
            raise ValueError("--ask-key requires hidden terminal input") from None
        if not key:
            raise ValueError("Empty key")
        return cls(key, timeout)

    def _post(self, call):
        req = urllib.request.Request(API_URL, data=compact(openai_body(call)).encode(),
                                     headers={"Authorization": "Bearer " + self._key,
                                              "Content-Type": "application/json"})
        try:
            with urllib.request.build_opener(NoRedirect).open(req, timeout=self.timeout) as response:
                data = response.read(LIMIT + 1)
            if len(data) > LIMIT:
                raise ProviderError("oversized")
            return decode_response(parse(data), call)
        except urllib.error.HTTPError as error:
            error.close()
            raise ProviderError(f"http_{error.code}", uncertain=error.code >= 500) from None
        except (OSError, TimeoutError, EOFError, http.client.HTTPException):
            raise ProviderError("network", uncertain=True) from None
        except (ValueError, UnicodeError):
            raise ProviderError("malformed_response") from None

    async def complete(self, call):
        return await asyncio.to_thread(self._post, call)


class Codex:
    """Reuse the authenticated CLI transport with a temporary, read-only project."""
    def __init__(self, model=None, timeout=180):
        if model and not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,100}", model):
            raise ValueError("Invalid Codex model")
        self.model, self.timeout = model, timeout

    async def complete(self, call):
        program = channels.executable("codex")
        if not program:
            raise ProviderError("missing_codex")
        argv = channels.command("codex", "cli")
        if self.model:
            argv[2:2] = ["--model", self.model]
        argv[2:2] = ["-c", 'model_reasoning_effort="low"']
        plan = {"target": "codex", "transport": "cli", "argv": argv, "executable": program,
                "prompt": call.prompt, "schema": call.schema, "timeout_seconds": self.timeout}
        receipt = {}
        try:
            answer = await channels.execute(plan, receipt)
            check(call.schema, answer)
        except (TimeoutError, channels.UnknownOutcome, OSError):
            raise ProviderError("cli_unknown", uncertain=True, usage=tokens(receipt.get("usage"))) from None
        except Invalid:
            raise ProviderError(receipt.get("diagnostic", "cli_contract"),
                                uncertain="exit_code" not in receipt or receipt["exit_code"] != 0,
                                usage=tokens(receipt.get("usage"))) from None
        return Reply(answer, None, tokens(receipt.get("usage")), receipt.get("session"))
