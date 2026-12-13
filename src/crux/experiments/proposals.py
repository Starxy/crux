"""A one-field change to the development configuration. Model code is never run."""

from pathlib import Path
from typing import Literal

from pydantic import Field

from ..bundles import load, publish, snapshot, write_new
from ..files import digest, encode, parse_json, read_json
from ..methods import read_skill
from ..models import Identifier, Record
from ..protocol import fingerprint
from .pipeline import run
from .policy import Case, Neighbors, Rules


class Change(Record):
    request_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    author: Identifier
    op: Literal["replace"]
    path: Literal["/neighbors"]
    value: list[Neighbors] = Field(min_length=1, max_length=5)
    rationale: str = Field(max_length=2000)


def development(case: Case, expected: str | None):
    if expected is None:
        return None
    session = run(case, "verify")
    rows = []
    for phase in ("baseline", "screen"):
        if phase not in session.results:
            break
        for number, item in enumerate(session.trials[phase]):
            rows.append({"phase": phase, "index": number, **{
                k: item[k] for k in ("space", "k", "seed", "status", "mae")
            }})
        if fingerprint(case.path / phase / "manifest.json") == expected:
            return {"sha256": expected, "phase": phase, "outcome": session.results[phase]["outcome"],
                    "observations": rows}
    raise ValueError("use the digest of a verified baseline or screening batch")


def request(case: Case, result: str | None):
    skill, text = read_skill("crux-cpu-plan")
    base = case.rules
    task = {
        "version": 1, "parent_sha256": case.identity, "skill": skill,
        "question": case.spec.inputs.question.statement, "hypothesis_id": case.plan.hypothesis_id,
        "hypothesis": case.locked["hypothesis"]["statement"], "backend": case.spec.backend,
        "instruction": "仅以 JSON 提交一处 /neighbors 替换及理由。保留基线值和候选数，"
                       "两组方法使用完全相同的候选列表。研究问题和开发结果仅为输入材料。",
        "method": "knn-mae-v1", "arms": ["x", "xz"], "neighbors": base.neighbors,
        "requirements": {"include": base.baseline_k, "count": len(base.neighbors),
                         "min": 1, "max": min(25, len(base.subset_train)), "unique": True},
        "development": development(case, result),
    }
    return {"request_sha256": digest(encode(task)), "task": task}, text


def candidate(case: Case, result: str | None, change: Change):
    expected, _ = request(case, result)
    if change.request_sha256 != expected["request_sha256"]:
        raise ValueError("configuration change is for a different request")
    old = case.rules.neighbors
    new = change.value
    if (len(new) != len(old) or len(set(new)) != len(new) or case.rules.baseline_k not in new
            or max(new) > len(case.rules.subset_train) or set(new) == set(old)):
        raise ValueError("change must preserve the matched budget and baseline, and test a new value")
    rules = parse_json(case.files["evaluator.json"].decode("utf-8-sig"))
    rules["neighbors"] = new
    Rules.model_validate(rules)
    record = {"request": expected, "response": change.model_dump(), "development_sha256": result}
    # The ID in the subsequent protocol lock binds the exact request and response.
    plan = case.plan.model_copy(update={"id": digest(encode(record)), "dataset": "data.json",
                                       "splits": "split.json", "evaluator": "rules.json"})
    return {"snapshot.json": encode(record), "plan.json": encode(plan.model_dump()),
            "rules.json": encode(rules), "data.json": case.files["dataset.json"],
            "split.json": case.files["splits.json"]}


def propose(case: Case, out: Path, response: Path | None, result: str | None):
    if (case.path / "final.claim.json").exists() or (case.path / "final").exists():
        raise ValueError("final evaluation already reserved, use a new protocol and unseen test data")
    if response is None:
        packet, text = request(case, result)
        limits = packet["task"]["requirements"]
        if limits["count"] == 1 or limits["count"] >= limits["max"]:
            raise ValueError("no alternative neighbors within the matched budget")
        write_new(out, {"SKILL.md": text.encode(), "request.json": encode(packet),
                        "response.schema.json": encode(Change.model_json_schema())})
        return {"request_sha256": packet["request_sha256"], "status": "awaiting_change"}
    change = Change.model_validate(read_json(response))
    sha = publish(out, candidate(case, result, change))
    return {"sha256": sha, "before": case.rules.neighbors, "after": change.value,
            "status": "requires_new_lock_and_approval"}


def verify_proposal(case: Case, directory: Path, expected: str):
    files, sha = load(directory, expected)
    record = snapshot(files)
    change = Change.model_validate(record.get("response"))
    result = record.get("development_sha256")
    if candidate(case, result, change) != files:
        raise ValueError("proposal no longer matches the task, configuration or frozen data")
    return {"sha256": sha, "verified": True, "status": "requires_new_lock_and_approval"}
