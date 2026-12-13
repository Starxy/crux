"""Only the fixed integer k-NN protocol can cross the execution boundary."""

from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field

from ..files import digest, encode, parse_json, read_bytes, read_json
from ..models import Identifier, Record
from ..protocol import Plan, Split, local_file, verify_plan
from ..storage import RunSpec

BASELINE = "1dbca6754243f86bfec0f8ddb1066b9e4cee9ed6"
PREDICTOR = "026a7e2bc6b2c6d7a0391c96bdacc691d60dbb2f6cdbf2d9b495630422bab597"
FIXTURE = "70872bb6c508ba3f3af233b2fe2e96aec9e08d05012e42bdc21afb76b2783a2d"
Coordinate = Annotated[int, Field(ge=-100_000, le=100_000)]
Neighbors = Annotated[int, Field(ge=1, le=25)]
Score = Annotated[float, Field(ge=0, le=200_000)]


class Sample(Record):
    id: Identifier
    x: Coordinate
    z: Coordinate
    y: Coordinate


class Rules(Record):
    version: Literal["knn-mae-v1"]
    subset_train: list[Identifier] = Field(min_length=1)
    subset_validation: list[Identifier] = Field(min_length=1)
    baseline_k: Neighbors
    expected_mae: list[Score]
    neighbors: list[Neighbors] = Field(min_length=1, max_length=5)
    min_gain: float = Field(gt=0, le=200_000)


class Approval(Record):
    scope_sha256: str
    reviewer: Identifier | None
    reviewed_on: str | None
    data_permitted: bool
    code_reviewed: bool
    resources_approved: bool
    holdout_approved: bool


@dataclass(frozen=True)
class Case:
    path: Path
    spec: RunSpec
    locked: dict
    identity: str
    plan: Plan
    split: Split
    rules: Rules
    rows: dict[str, Sample]
    files: dict[str, bytes]
    code: dict[str, bytes]

    @property
    def scope(self) -> dict:
        return {"protocol_sha256": self.identity, "code": {k: digest(v) for k, v in self.code.items()},
                "run_manifest_sha256": self.locked["run_manifest_sha256"], "protocol": self.rules.version,
                "max_processes": len(self.rules.neighbors) * 2 * self.plan.budget.trials_per_method,
                "per_trial_seconds": self.plan.budget.seconds_per_trial,
                "max_concurrent_processes": 1, "test_policy": self.plan.final_test_policy}

    def request(self) -> dict:
        return Approval(scope_sha256=digest(encode(self.scope)), reviewer=None, reviewed_on=None,
                        data_permitted=False, code_reviewed=False, resources_approved=False,
                        holdout_approved=False).model_dump()

    def authorize(self, approval: Path | None, fixture: bool) -> dict:
        if fixture and approval is None:
            identity = digest(encode({"plan": self.plan.model_dump(), "sha256": self.locked["sha256"],
                                      "inputs": self.spec.inputs.model_dump(exclude={"question": {"project_id"}})}))
            if identity != FIXTURE or self.spec.backend != "fake":
                raise ValueError("--fixture is only for the unchanged synthetic example and Fake input")
            return {"kind": "fixture", "scope_sha256": digest(encode(self.scope))}
        if not approval or fixture:
            raise ValueError("explicit --approval or --fixture required")
        return self.attest(Approval.model_validate(read_json(approval)))

    def attest(self, record: Approval) -> dict:
        if (record.scope_sha256 != digest(encode(self.scope)) or not record.reviewer or not record.reviewed_on
                or not all((record.code_reviewed, record.data_permitted, record.resources_approved,
                            record.holdout_approved))):
            raise ValueError("missing approval or approval scope changed")
        stamp = date.fromisoformat(record.reviewed_on)
        if stamp.isoformat() != record.reviewed_on or not (
            datetime.fromisoformat(self.spec.created_at).date() <= stamp <= datetime.now(UTC).date()
        ):
            raise ValueError("invalid approval date (use UTC)")
        return {"kind": "attestation", **record.model_dump()}


def validate(plan: Plan, rules: Rules, split: Split, rows: list[Sample]) -> None:
    if (plan.baseline_commit != BASELINE or plan.primary_metric != "mae"
            or plan.acceptance_criteria != ["min_gain_each_seed"]
            or plan.controls != ["tuned_x"] or plan.ablations != ["remove_z"]
            or plan.final_test_policy != "one_locked_batch_and_one_independent_rerun"):
        raise ValueError("unsupported CPU protocol or baseline revision")
    if (len(plan.seeds) > 3 or max(plan.seeds) > 2**31 - 1 or plan.budget.seconds_per_trial > 5
            or not 3 * len(plan.seeds) <= plan.budget.trials_per_method <= 9):
        raise ValueError("CPU budget must cover screening, final evaluation and one audit within limits")
    ids = [s.id for s in rows]
    if (len(ids) > 512 or len(set(ids)) != len(ids)
            or set(split.train + split.validation + split.test) != set(ids)):
        raise ValueError("expected at most 512 unique samples, exactly matching split IDs")
    for subset, full in ((rules.subset_train, split.train), (rules.subset_validation, split.validation)):
        if len(subset) != len(set(subset)) or set(subset) - set(full):
            raise ValueError("invalid or overlapping subset")
    if (rules.baseline_k not in rules.neighbors or len(set(rules.neighbors)) != len(rules.neighbors)
            or max(rules.neighbors) > len(rules.subset_train) or len(rules.expected_mae) != len(plan.seeds)):
        raise ValueError("invalid candidates or baseline targets")


def read_case(run: Path, plan_path: Path, lock: Path, expected: str) -> Case:
    run = run.resolve()
    verify_plan(run, plan_path, lock, expected)
    raw = read_bytes(lock)
    if digest(raw) != expected:
        raise ValueError("lock changed")
    locked = parse_json(raw.decode())
    spec = RunSpec.model_validate(parse_json((run / "run.json").read_text("utf-8")))
    if (run.parent.name != "runs" or run.parents[1].name != spec.inputs.question.project_id
            or run.parents[2].name != "projects" or spec.backend != locked["backend"]):
        raise ValueError("use the original Crux project location")
    plan = Plan.model_validate(locked["plan"])
    folder = plan_path.resolve().parent
    files = {}
    for name in ("dataset", "splits", "evaluator"):
        data = read_bytes(local_file(folder, getattr(plan, name)))
        if digest(data) != locked["sha256"][name]:
            raise ValueError("input changed after verification")
        files[name + ".json"] = data
    split = Split.model_validate(parse_json(files["splits.json"].decode("utf-8-sig")))
    rules = Rules.model_validate(parse_json(files["evaluator.json"].decode("utf-8-sig")))
    samples = parse_json(files["dataset.json"].decode("utf-8-sig"))
    if not isinstance(samples, list):
        raise ValueError("expected a JSON array of numeric rows")
    rows = [Sample.model_validate(row) for row in samples]
    validate(plan, rules, split, rows)
    code = {name: Path(__file__).with_name(name).read_bytes() for name in
            ("worker.py", "evaluator.py", "trials.py", "policy.py", "session.py", "pipeline.py", "integrity.py")}
    if digest(code["worker.py"]) != PREDICTOR:
        raise ValueError("predictor code does not match the pinned baseline")
    path = run.parents[1] / "experiments" / expected
    if path.resolve() != path:
        raise ValueError("experiment path must stay in the project")
    return Case(path, spec, locked, expected, plan, split, rules, {s.id: s for s in rows}, files, code)
