"""One immutable input snapshot per run. Only the controller writes records."""

import json
import os
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from uuid import uuid4

from .config import Config
from .files import digest, encode
from .models import Inputs, Record


def now() -> str:
    return datetime.now(UTC).isoformat()


def atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    try:
        with temp.open("xb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


class RunSpec(Record):
    workflow: Literal["assess", "ideate", "baseline"]
    backend: Literal["fake", "codex"]
    inputs: Inputs
    config: Config
    created_at: str


class Run:
    def __init__(self, path: Path, spec: RunSpec):
        self.path = path
        self.spec = spec
        self.hashes: dict[str, str] = {}
        created = datetime.fromisoformat(spec.created_at).timestamp()
        # A resumed run inherits the original wall clock deadline.
        self.deadline = time.monotonic() + created + spec.config.limits.max_wall_clock_seconds - time.time()

    @classmethod
    def create(cls, workspace: Path, spec: RunSpec) -> "Run":
        root = workspace.resolve()
        project = spec.inputs.question.project_id
        path = root / "projects" / project / "runs" / uuid4().hex
        if not path.resolve().is_relative_to(root):
            raise ValueError("run path escapes workspace")
        path.mkdir(parents=True, exist_ok=False)
        run = cls(path, spec)
        run.record("run.json", spec.model_dump())
        run.save("research-goal.md", (spec.inputs.question.statement + "\n").encode())
        for item in spec.inputs.evidence:
            run.record(f"evidence/{item.id}.json", item.model_dump())
        run.event("created", workflow=spec.workflow, backend=spec.backend)
        return run

    def save(self, name: str, data: bytes) -> None:
        path = self.path / name
        if path.exists():
            if path.read_bytes() != data:
                raise ValueError(f"artifact conflict: {name}")
        else:
            atomic_write(path, data)
        self.hashes[name] = digest(data)

    def record(self, name: str, data: dict) -> None:
        self.save(name, encode(data))

    def event(self, kind: str, **fields) -> None:
        entry = {"time": now(), "event": kind, **fields}
        with (self.path / "events.jsonl").open("a", encoding="utf-8", newline="\n") as stream:
            stream.write(json.dumps(entry, ensure_ascii=False, allow_nan=False) + "\n")

    def finish(self, summary: dict, report: str) -> None:
        self.event("stopped", status=summary["status"], calls=summary["calls"])
        atomic_write(self.path / "summary.json", encode(summary))
        atomic_write(self.path / "report.md", report.encode())
        for name in ("events.jsonl", "summary.json", "report.md"):
            self.hashes[name] = digest((self.path / name).read_bytes())
        atomic_write(self.path / "manifest.json", encode(self.hashes))
