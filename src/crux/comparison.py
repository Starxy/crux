"""Compare observables only. Never infer research quality from schema validity."""

from collections import Counter
from datetime import datetime
from pathlib import Path

from .config import AgentMode
from .files import digest, encode, parse_json
from .ranking import neighbors, replay
from .storage import RunSpec, verify


def accounting(path: Path, summary: dict) -> tuple[list[dict], int, float]:
    """Walk verified parents. Count each started attempt only in its original run."""
    visited = set()
    attempts = []
    started = 0
    elapsed = 0.0
    while True:
        if path in visited:
            raise ValueError("cyclic run history")
        visited.add(path)
        events = [parse_json(line) for line in (path / "events.jsonl").read_text("utf-8").splitlines()]
        elapsed += (datetime.fromisoformat(events[-1]["time"])
                    - datetime.fromisoformat(events[0]["time"])).total_seconds()
        manifest = parse_json((path / "manifest.json").read_text("utf-8"))
        for event in events:
            if event["event"] != "started":
                continue
            started += 1
            name = f"tasks/{event['task']}/{event['attempt']}/result.json"
            if name in manifest:
                attempts.append(parse_json((path / name).read_text("utf-8")))
        parent = summary.get("parent")
        if not parent:
            return attempts, started, round(elapsed, 2)
        if not parent["run_id"].isalnum():
            raise ValueError("invalid parent run ID")
        path = path.parent / parent["run_id"]
        summary = verify(path)
        if digest((path / "manifest.json").read_bytes()) != parent["manifest_sha256"]:
            raise ValueError("parent manifest changed")


def measure(path: Path, expected: AgentMode) -> tuple[RunSpec, dict]:
    path = path.resolve()
    result = verify(path)
    spec = RunSpec.model_validate(parse_json((path / "run.json").read_text("utf-8")))
    if result["status"] != "succeeded" or spec.config.agent_mode != expected:
        raise ValueError(f"expected a completed {expected}-agent run: {path.name}")
    if result.get("agent_mode", expected) != expected or result["workflow"] != spec.workflow:
        raise ValueError("workflow or agent mode does not match the input snapshot")
    if spec.workflow == "ideate" and expected == "multi":
        eligible = [d["target_id"] for d in result["decisions"] if d["outcome"] == "eligible"]
        if result["ranking"] != replay(eligible, result["matches"], spec.config.ranking):
            raise ValueError("ranking does not match saved decisions")
    attempts, started, elapsed = accounting(path, result)
    usage = Counter()
    for task in attempts:
        usage.update(task["usage"])
    metrics = {
        "run_id": path.name, "project_id": spec.inputs.question.project_id,
        "agent_mode": expected, "workflow": spec.workflow, "reviews": len(result["reviews"]),
        "calls": started, "wall_seconds": elapsed, "final_run_slots": result["calls"],
        "missing_results": started - len(attempts),
        "parent": result.get("parent"),
        "failed_attempts": sum(t["state"] != "succeeded" for t in attempts),
        "usage": dict(usage), "usage_reports": sum(bool(t["usage"]) for t in attempts),
        "models_reported": sorted({t["model"] for t in attempts if t["model"]}),
        "cli_versions": sorted({t["cli_version"] for t in attempts}),
    }
    if spec.workflow == "assess":
        metrics.update({
            "review_verdicts": {r["role"]: r["verdict"] for r in result["reviews"]},
            "outcome": result["decisions"][0]["outcome"],
            "evidence_ids": sorted({
                eid for r in result["reviews"] for eid in r["supporting_evidence"] + r["contradicting_evidence"]
            }),
        })
        return spec, metrics
    initial = [h for h in result["hypotheses"] if not h["parent_ids"]]
    cited = [h for h in initial if h["supporting_evidence"] or h["contradicting_evidence"]]
    sources = {e.id: e.source_id for e in spec.inputs.evidence}
    used = {
        eid for h in initial for eid in h["supporting_evidence"] + h["contradicting_evidence"]
    }
    metrics.update({
        "initial_candidates": len(initial),
        "initial_with_evidence": len(cited),
        "distinct_sources_cited": len({sources[key] for key in used}),
        "exact_duplicates": len(result["duplicates"]),
        "initial_text_neighbors": neighbors(initial),
        "children": len(result["hypotheses"]) - len(initial),
        "comparisons": len(result["matches"]),
        "skipped_matches": result.get("skipped_matches", []),
        "eligible": len(result["ranking"].get("standings", [])) if expected == "multi" else None,
    })
    return spec, metrics


def compare(baseline: Path, ideate: Path) -> dict:
    a, solo = measure(baseline, "single")
    b, structured = measure(ideate, "multi")
    # Preserve the public output keys for the original baseline/ideate command.
    legacy = a.workflow == "baseline" and b.workflow == "ideate"
    if not legacy and a.workflow != b.workflow:
        raise ValueError("comparison requires the same workflow")
    # Storage labels may differ. Question text, scope, criteria and evidence must match.
    exclude = {"question": {"project_id"}}
    data = a.inputs.model_dump(exclude=exclude)
    if (data != b.inputs.model_dump(exclude=exclude) or a.backend != b.backend
            or a.config.with_mode("multi") != b.config):
        raise ValueError("comparison requires identical inputs, configuration and backend")
    output = {
        "inputs_sha256": digest(encode(data)), "backend": a.backend,
        "limits": a.config.limits.model_dump(),
        "limitations": [
            "共同预算是单次运行上限。调用数和耗时含失败前序运行，复用任务仅计一次。",
            "未返回的模型标识和用量无法核实。研究输入哈希排除项目目录标识。",
            "引用计数只表示 ID 可追溯。语义重复、主张支持程度与科学价值需人工核查。",
        ],
    }
    if legacy:
        output.update(baseline=solo, ideate=structured)
    else:
        output.update(workflow=b.workflow, single=solo, multi=structured)
    return output
