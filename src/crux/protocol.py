"""Freeze a proposed experiment for review. No code is imported or executed."""

import hashlib
from pathlib import Path
from typing import Annotated, Self

from pydantic import Field, model_validator

from .files import digest, encode, read_json
from .models import Identifier, Nonempty, Record
from .storage import verify


class Split(Record):
    train: Nonempty
    validation: Nonempty
    test: Nonempty

    @model_validator(mode="after")
    def disjoint(self) -> Self:
        ids = self.train + self.validation + self.test
        if len(set(ids)) != len(ids):
            raise ValueError("duplicate or overlapping split IDs")
        return self


class Budget(Record):
    seconds_per_trial: int = Field(gt=0)
    trials_per_method: int = Field(gt=0)


class Plan(Record):
    id: Identifier
    hypothesis_id: Identifier
    baseline_commit: str = Field(pattern=r"^(?:[a-f0-9]{40}|[a-f0-9]{64})$")
    dataset: str
    data_license: str
    splits: str
    evaluator: str
    seeds: list[Annotated[int, Field(ge=0)]] = Field(min_length=1)
    budget: Budget
    primary_metric: str
    acceptance_criteria: Nonempty
    controls: Nonempty
    ablations: Nonempty
    final_test_policy: str

    @model_validator(mode="after")
    def check_seeds(self) -> Self:
        if len(set(self.seeds)) != len(self.seeds) or len(self.seeds) > self.budget.trials_per_method:
            raise ValueError("seeds must be distinct and fit the trial budget")
        return self


def local_file(root: Path, name: str) -> Path:
    relative = Path(name)
    if relative.anchor or ".." in relative.parts or ":" in name:
        raise ValueError("experiment files must be relative to the plan")
    file = root / relative
    if file.resolve() != file or not file.is_file():
        raise ValueError(f"missing or linked experiment file: {name}")
    return file


def fingerprint(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def snapshot(run: Path, source: Path) -> bytes:
    summary = verify(run)
    if summary["workflow"] != "ideate" or summary["status"] != "succeeded":
        raise ValueError("requires completed ideation")
    if summary.get("agent_mode") == "single":
        raise ValueError("single-agent proposals have no independent eligibility decision")
    plan = Plan.model_validate(read_json(source))
    if not any(d["target_id"] == plan.hypothesis_id and d["outcome"] == "eligible"
               for d in summary["decisions"]):
        raise ValueError("select an eligible hypothesis")
    idea = next(h for h in summary["hypotheses"] if h["id"] == plan.hypothesis_id)
    root = source.resolve().parent
    files = {name: local_file(root, getattr(plan, name)) for name in ("dataset", "splits", "evaluator")}
    if len(set(files.values())) != len(files):
        raise ValueError("dataset, splits and evaluator must be distinct files")
    split = Split.model_validate(read_json(files["splits"]))
    return encode({
        "format": 1, "status": "pending_human_approval", "backend": summary["backend"],
        "run_manifest_sha256": fingerprint(run / "manifest.json"),
        "hypothesis": idea, "plan": plan.model_dump(),
        "split_sizes": {k: len(ids) for k, ids in split.model_dump().items()},
        "sha256": {name: fingerprint(path) for name, path in files.items()},
    })


def freeze(run: Path, source: Path, lock: Path) -> str:
    data = snapshot(run, source)
    lock.parent.mkdir(parents=True, exist_ok=True)
    with lock.open("xb") as stream:
        stream.write(data)
    return digest(data)


def verify_plan(run: Path, source: Path, lock: Path, expected: str) -> None:
    if fingerprint(lock) != expected:
        raise ValueError("protocol lock does not match expected SHA256")
    if digest(snapshot(run, source)) != expected:
        raise ValueError("plan, dataset, splits, evaluator or source run changed")
