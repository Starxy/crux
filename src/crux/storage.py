"""One immutable input snapshot per run. Only the controller writes records."""

import json
import os
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, Self
from uuid import uuid4

from pydantic import Field, model_validator

from .budget import Budget, load_budget
from .config import Config
from .files import digest, encode, parse_json
from .ledger import Ledger
from .literature.retrieval import Library
from .methods import read_skill, versions
from .models import Identifier, Inputs, Proposal, Record, ScientistInput, Steering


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


class Control(Record):
    run_id: Identifier
    manifest_sha256: str = Field(pattern="^[a-f0-9]{64}$")
    reference_calls: int = Field(ge=1)


class RunSpec(Record):
    workflow: Literal["ideate", "baseline"]
    backend: Literal["fake", "codex"]
    inputs: Inputs
    config: Config
    created_at: str
    budget: Budget | None = None
    skills: dict[str, str] = Field(default_factory=versions)
    literature: dict | None = None
    library: Library | None = None
    scientist: ScientistInput | None = None
    steering: Steering | None = None
    control: Control | None = None

    @model_validator(mode="after")
    def validate_inputs(self) -> Self:
        if (self.workflow == "baseline") != (self.control is not None):
            raise ValueError("a baseline must be paired with a completed search")
        if self.budget and self.budget.backend != self.backend:
            raise ValueError("budget backend does not match the run")
        for proposal in self.seeds:
            proposal.check_evidence(self.inputs.evidence_ids)
        return self

    @property
    def invocation_limit(self) -> int:
        cap = self.config.limits.max_agent_invocations
        return min(cap, self.control.reference_calls) if self.control else cap

    @property
    def seeds(self) -> list[Proposal]:
        seeds = list(self.scientist.hypotheses) if self.scientist else []
        if self.steering:
            seeds.extend(r.proposal for r in self.steering.reviews)
        return seeds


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


def search_source(path: Path, backend: str, *, allow_paused: bool = False) -> tuple[Path, RunSpec, dict]:
    """Validate the exact search snapshot before creating a fresh, independent run."""
    path = path.resolve()
    result = verify(path)
    spec = RunSpec.model_validate(parse_json((path / "run.json").read_text("utf-8")))
    statuses = {"succeeded", "paused"} if allow_paused else {"succeeded"}
    if (spec.workflow != "ideate" or result["workflow"] != "ideate" or result["status"] not in statuses
            or spec.backend != backend or result["backend"] != backend):
        raise ValueError("expected an eligible Co-Scientist run with the same explicit backend")
    if (path.parent.name != "runs" or path.parents[1].name != spec.inputs.question.project_id
            or path.parents[2].name != "projects"):
        raise ValueError("unexpected source run location")
    return path.parents[3], spec, result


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
        if spec.skills != versions():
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
            # A paused source has no overview yet. Preserve explicit nulls so
            # snapshots round-trip even when a required field is nullable.
            run.record("run.json", spec.model_dump())
            if spec.literature is not None:
                run.record("literature.json", spec.literature)
            if spec.scientist:
                run.record("scientist.json", spec.scientist.model_dump())
            if spec.steering:
                run.record("steering.json", spec.steering.model_dump())
            for name in spec.skills:
                run.save(f"skills/{name}/SKILL.md", read_skill(name)[1].encode())
            run.save("research-goal.md", (spec.inputs.question.statement + "\n").encode())
            for item in spec.inputs.evidence:
                run.record(f"evidence/{item.id}.json", item.model_dump())
            run.event("created", workflow=spec.workflow, backend=spec.backend)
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
            if spec.skills != versions():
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
