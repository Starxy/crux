"""Compare observables only. Never infer research quality from schema validity."""

from collections import Counter
from datetime import datetime
from pathlib import Path

from .files import digest, encode, parse_json
from .ranking import neighbors, replay
from .storage import RunSpec, verify


def measure(path: Path, expected: str) -> tuple[RunSpec, dict]:
    result = verify(path)
    spec = RunSpec.model_validate(parse_json((path / "run.json").read_text("utf-8")))
    if spec.workflow != expected or result["status"] != "succeeded":
        raise ValueError(f"expected a completed {expected} run")
    if expected == "ideate":
        eligible = [d["target_id"] for d in result["decisions"] if d["outcome"] == "eligible"]
        if result["ranking"] != replay(eligible, result["matches"], spec.config.ranking):
            raise ValueError("ranking does not match saved decisions")
    attempts = []
    for name in parse_json((path / "manifest.json").read_text("utf-8")):
        if name.startswith("tasks/") and name.endswith("/result.json"):
            attempts.append(parse_json((path / name).read_text("utf-8")))
    initial = [h for h in result["hypotheses"] if not h["parent_ids"]]
    cited = [h for h in initial if h["supporting_evidence"] or h["contradicting_evidence"]]
    sources = {e.id: e.source_id for e in spec.inputs.evidence}
    used = {
        eid for h in initial for eid in h["supporting_evidence"] + h["contradicting_evidence"]
    }
    usage = Counter()
    for task in attempts:
        usage.update(task["usage"])
    events = (path / "events.jsonl").read_text("utf-8").splitlines()
    wall = datetime.fromisoformat(parse_json(events[-1])["time"]) - datetime.fromisoformat(spec.created_at)
    return spec, {
        "run_id": path.name, "calls": result["calls"], "wall_seconds": round(wall.total_seconds(), 2),
        "parent": result.get("parent"),
        "failed_attempts": sum(t["state"] != "succeeded" for t in attempts),
        "usage": dict(usage), "usage_reports": sum(bool(t["usage"]) for t in attempts),
        "models_reported": sorted({t["model"] for t in attempts if t["model"]}),
        "cli_versions": sorted({t["cli_version"] for t in attempts}),
        "initial_candidates": len(initial),
        "initial_with_evidence": len(cited),
        "distinct_sources_cited": len({sources[key] for key in used}),
        "exact_duplicates": len(result["duplicates"]),
        "initial_text_neighbors": neighbors(initial),
        "children": len(result["hypotheses"]) - len(initial),
        "reviews": len(result["reviews"]), "comparisons": len(result["matches"]),
        "eligible": len(result["ranking"].get("standings", [])) if expected == "ideate" else None,
    }


def compare(baseline: Path, ideate: Path) -> dict:
    a, solo = measure(baseline, "baseline")
    b, structured = measure(ideate, "ideate")
    if a.inputs != b.inputs or a.config != b.config or a.backend != b.backend:
        raise ValueError("comparison requires identical inputs, configuration and backend")
    return {
        "inputs_sha256": digest(encode(a.inputs.model_dump())), "backend": a.backend,
        "limits": a.config.limits.model_dump(), "baseline": solo, "ideate": structured,
        "limitations": [
            "共同预算是上限，实际消耗另列。未返回的模型标识和用量无法核实。",
            "引用计数只表示 ID 可追溯。语义重复、主张支持程度与科学价值需人工核查。",
        ],
    }
