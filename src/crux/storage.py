"""One immutable input snapshot per run. Only the controller writes records."""

import json
import os
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, Self
from uuid import uuid4

from pydantic import model_validator

from .budget import Budget, load_budget
from .config import Config
from .files import digest, encode, parse_json
from .ledger import Ledger
from .methods import read_skill, versions
from .models import Inputs, Record


def now() -> str:
    return datetime.now(UTC).isoformat()


def compatible(skills: dict[str, str]) -> bool:
    # New, unused methods may be added without invalidating old snapshots.
    return bool(skills) and skills.items() <= versions().items()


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
    budget: Budget | None = None
    skills: dict[str, str] | None = None
    literature: dict | None = None

    @model_validator(mode="after")
    def baseline_is_single(self) -> Self:
        if self.budget and self.budget.backend != self.backend:
            raise ValueError("budget backend does not match the run")
        # This also gives pre-mode baseline snapshots their original semantics.
        if self.workflow == "baseline" and self.config.agent_mode != "single":
            self.config = self.config.with_mode("single")
        return self


def artifact_path(path: Path, name: str) -> Path:
    target = path / name
    resolved = target.resolve()
    if not resolved.is_relative_to(path) or resolved != target:
        raise ValueError(f"invalid artifact path: {name}")
    return target


def verify_files(path: Path, hashes: dict[str, str]) -> None:
    for name, expected in hashes.items():
        target = artifact_path(path, name)
        if not target.is_file() or digest(target.read_bytes()) != expected:
            raise ValueError(f"missing or changed artifact: {name}")


def verify(path: Path) -> dict:
    path = path.resolve()
    manifest = artifact_path(path, "manifest.json").read_bytes()
    ledger = Ledger(path)
    try:
        if ledger.manifest_hash != digest(manifest):
            raise ValueError("manifest does not match the ledger")
        hashes = parse_json(manifest.decode())
        if not {"run.json", "summary.json", "events.jsonl", "report.md"} <= hashes.keys():
            raise ValueError("incomplete run manifest")
        if not ledger.artifacts.items() <= hashes.items():
            raise ValueError("missing ledger entries in manifest")
        verify_files(path, hashes)
        return parse_json((path / "summary.json").read_text(encoding="utf-8"))
    finally:
        ledger.close()


class Run:
    def __init__(self, path: Path, spec: RunSpec, ledger: Ledger):
        self.path = path
        self.spec = spec
        self.ledger = ledger
        self.hashes = ledger.artifacts
        created = datetime.fromisoformat(spec.created_at).timestamp()
        # A resumed run inherits the original wall clock deadline.
        self.deadline = time.monotonic() + created + spec.config.limits.max_wall_clock_seconds - time.time()

    @classmethod
    def create(cls, workspace: Path, spec: RunSpec) -> "Run":
        if spec.skills is not None and not compatible(spec.skills):
            raise ValueError("skill versions differ from the package")
        root = workspace.resolve()
        project = spec.inputs.question.project_id
        path = root / "projects" / project / "runs" / uuid4().hex
        if not path.resolve().is_relative_to(root):
            raise ValueError("run path escapes workspace")
        if spec.budget and load_budget(root, spec.budget.name, spec.backend) != spec.budget:
            raise ValueError("shared budget identity or limit changed")
        path.mkdir(parents=True, exist_ok=False)
        run = cls(path.resolve(), spec, Ledger(path, create=True))
        try:
            if spec.budget:
                run.ledger.bind(root, spec.budget)
            run.record("run.json", spec.model_dump(exclude_none=True))
            if spec.literature is not None:
                run.record("literature.json", spec.literature)
            for name in spec.skills or {}:
                run.save(f"skills/{name}/SKILL.md", read_skill(name)[1].encode())
            run.save("research-goal.md", (spec.inputs.question.statement + "\n").encode())
            for item in spec.inputs.evidence:
                run.record(f"evidence/{item.id}.json", item.model_dump())
            run.event("created", workflow=spec.workflow, backend=spec.backend,
                      agent_mode=spec.config.agent_mode)
            return run
        except BaseException:
            run.ledger.close()
            raise

    @classmethod
    def retry(cls, directory: Path, backend: str, skip_failed_matches: bool = False,
              budget: str | None = None) -> "Run":
        """Explicit new run after failure. Keep successful task histories and their cost."""
        parent = directory.resolve()
        summary = verify(parent)
        if summary["status"] != "failed" or summary["backend"] != backend:
            raise ValueError("retry requires a failed run with the same explicit backend")
        spec = RunSpec.model_validate(parse_json((parent / "run.json").read_text("utf-8")))
        if (spec.backend != backend or parent.parent.name != "runs"
                or parent.parents[1].name != spec.inputs.question.project_id
                or parent.parents[2].name != "projects"):
            raise ValueError("unexpected source run location or backend")
        if budget is not None:
            selected = load_budget(parent.parents[3], budget, backend)
            if spec.budget and spec.budget != selected:
                raise ValueError("cannot replace the original shared budget")
            spec = spec.model_copy(update={"budget": selected})
        manifest = (parent / "manifest.json").read_bytes()
        hashes = parse_json(manifest.decode())
        omitted = dict(summary.get("parent", {}).get("omitted_matches", {}))
        run = cls.create(parent.parents[3], spec.model_copy(update={"created_at": now()}))
        try:
            for name in hashes:
                if not name.startswith("tasks/") or not name.endswith("/result.json"):
                    continue
                result = parse_json((parent / name).read_text("utf-8"))
                if result["state"] != "succeeded":
                    if skip_failed_matches and result["state"] == "failed" and result["type"] == "pairwise":
                        omitted[result["id"]] = result["idempotency_key"]
                    continue
                prefix = f"tasks/{result['id']}/"
                for file in hashes:
                    if file.startswith(prefix):
                        data = artifact_path(parent, file).read_bytes()
                        if digest(data) != hashes[file]:
                            raise ValueError(f"changed parent artifact: {file}")
                        run.save(file, data)
                run.ledger.inherit(result)
            run.record("parent.json", {
                "run_id": parent.name, "manifest_sha256": digest(manifest),
                "inherited_calls": run.ledger.calls, "parent_calls": summary["calls"],
                "omitted_matches": omitted,
            })
            run.event("inherited", run_id=parent.name, calls=run.ledger.calls)
            return run
        except BaseException:
            run.ledger.close()
            raise

    @classmethod
    def reopen(cls, directory: Path, backend: str) -> "Run | dict":
        path = directory.resolve()
        ledger = Ledger(path)
        try:
            spec = RunSpec.model_validate(parse_json(artifact_path(path, "run.json").read_text("utf-8")))
            if backend != spec.backend:
                raise ValueError(f"resume requires explicit matching backend: {spec.backend}")
            if spec.skills is not None and not compatible(spec.skills):
                raise ValueError("skill versions differ from the original run")
            run = cls(path, spec, ledger)
            if "run.json" not in run.hashes:
                raise ValueError("missing input snapshot")
            verify_files(path, run.hashes)
            if ledger.manifest_hash:
                verify(path)
            if spec.budget:
                if (path.parent.name != "runs" or path.parents[1].name != spec.inputs.question.project_id
                        or path.parents[2].name != "projects"):
                    raise ValueError("unexpected location for a budgeted run")
                ledger.bind(path.parents[3], spec.budget)
            previous = ledger.acquire()
            if previous not in {"running", "paused", "cancelled"}:
                result = verify(path)
                ledger.close()
                return result
            run.event("resumed", previous=previous)
            return run
        except BaseException:
            ledger.close()
            raise

    def save(self, name: str, data: bytes) -> None:
        path = artifact_path(self.path, name)
        if path.exists():
            if path.read_bytes() != data:
                raise ValueError(f"artifact conflict: {name}")
        else:
            atomic_write(path, data)
        if name not in self.hashes:
            self.hashes[name] = digest(data)
            self.ledger.record(name, self.hashes[name])

    def record(self, name: str, data: dict) -> None:
        self.save(name, encode(data))

    def event(self, kind: str, **fields) -> None:
        entry = {"time": now(), "event": kind, **fields}
        path = artifact_path(self.path, "events.jsonl")
        with path.open("a", encoding="utf-8", newline="\n") as stream:
            stream.write(json.dumps(entry, ensure_ascii=False, allow_nan=False) + "\n")

    def finish(self, summary: dict, report: str) -> None:
        self.ledger.renew()
        self.event("stopped", status=summary["status"], calls=summary["calls"])
        atomic_write(artifact_path(self.path, "summary.json"), encode(summary))
        atomic_write(artifact_path(self.path, "report.md"), report.encode())
        for name in ("events.jsonl", "summary.json", "report.md"):
            self.hashes[name] = digest((self.path / name).read_bytes())
        manifest = encode(self.hashes)
        atomic_write(artifact_path(self.path, "manifest.json"), manifest)
        self.ledger.finish(summary["status"], digest(manifest))
