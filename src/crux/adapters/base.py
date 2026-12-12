"""A single bounded invocation, never an agent tool loop."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from ..models import Record


class Request(Record):
    id: str
    kind: str
    role: str
    instructions: str
    data: dict


@dataclass
class Response:
    body: bytes = b""
    exit_code: int | None = 0
    stdout: bytes = b""
    stderr: bytes = b""
    error: str | None = None
    retryable: bool = False
    session_id: str | None = None
    model: str | None = None
    usage: dict = field(default_factory=dict)


class Adapter(Protocol):
    name: str
    version: str

    async def invoke(self, request: Request, *, workdir: Path) -> Response: ...
