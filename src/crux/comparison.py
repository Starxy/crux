"""Compare observables only. Never infer research quality from schema validity."""

from pathlib import Path

from .config import AgentMode
from .diagnostics import history
from .files import digest, encode, parse_json
from .ranking import neighbors, replay
from .storage import RunSpec, verify


def accounting(path: Path, summary: dict) -> tuple[list[dict], int, float]:
    """Retain the original return order, newest run first, for callers of accounting."""
    trace = history(path, summary)
    by_run = {run["run_id"]: [] for run in trace.runs}
    for attempt in trace.attempts:
        if attempt.result is not None:
            by_run[attempt.run_id].append(attempt.result)
    results = [result for batch in reversed(by_run.values()) for result in batch]
    return results, len(trace.attempts), trace.metrics()["wall_seconds"]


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
    metrics = {
        **history(path, result).metrics(),
        "run_id": path.name, "project_id": spec.inputs.question.project_id,
        "agent_mode": expected, "workflow": spec.workflow, "reviews": len(result["reviews"]),
        "final_run_slots": result["calls"], "parent": result.get("parent"),
    }
    if spec.budget:
        metrics["budget"] = spec.budget.model_dump()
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
        "meta_reviews": len(result.get("meta_reviews", [])),
        "graph_rounds": len(result.get("graphs", [])),
        "debates": len(result.get("debates", [])),
        "stop": result.get("stop"),
        "feedback_responses": [r["decision"] for batch in result.get("feedback_responses", [])
                               for r in batch["responses"]],
        "comparisons": len(result["matches"]),
        "skipped_matches": result.get("skipped_matches", []),
        "eligible": len(result["ranking"].get("standings", [])) if expected == "multi" else None,
    })
    return spec, metrics


def shared_inputs(a: RunSpec, b: RunSpec) -> dict:
    # Storage labels may differ. Question text, scope, criteria and evidence must match.
    exclude = {"question": {"project_id"}}
    data = a.inputs.model_dump(exclude=exclude)
    if (data != b.inputs.model_dump(exclude=exclude) or a.backend != b.backend or a.skills != b.skills
            or a.literature != b.literature
            or a.config.with_mode("multi") != b.config.with_mode("multi")):
        raise ValueError("comparison requires identical inputs, configuration and backend")
    return data


FACTORS = {"feedback": ("evolution", "feedback"), "strategies": ("evolution", "strategies"),
           "adaptive": ("ranking", "adaptive"), "proximity": ("ranking", "proximity"),
           "debate_rounds": ("ranking", "debate_rounds")}


def contrast(control: Path, treatment: Path, factor: str) -> dict:
    """Same workflow and conditions except for a single declared change."""
    a, left = measure(control, "multi")
    b, right = measure(treatment, "multi")
    if factor not in FACTORS or a.workflow != "ideate" or b.workflow != "ideate":
        raise ValueError("expected a supported factor and two multi-agent ideation runs")
    section, key = FACTORS[factor]
    first, second = a.config.model_dump(), b.config.model_dump()
    old, new = first[section][key], second[section][key]
    if old == new:
        raise ValueError("selected factor did not change")
    second[section][key] = old
    data = shared_inputs(a, b.model_copy(update={"config": type(b.config).model_validate(second)}))
    return {"factor": factor, "from": old, "to": new, "control": left, "treatment": right,
            "backend": a.backend, "limits": a.config.limits.model_dump(), "inputs_sha256": digest(encode(data)),
            "limitations": ["仅核对输入和调用上限。实际消耗、模型版本和人工复核需另行对照。"]}


def compare(baseline: Path, ideate: Path) -> dict:
    a, solo = measure(baseline, "single")
    b, structured = measure(ideate, "multi")
    # Preserve the public output keys for the original baseline/ideate command.
    legacy = a.workflow == "baseline" and b.workflow == "ideate"
    if not legacy and a.workflow != b.workflow:
        raise ValueError("comparison requires the same workflow")
    data = shared_inputs(a, b)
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
    if a.budget or b.budget:
        output["limitations"].append(
            "共享预算可能受其他运行占用。请核对各组预算及开始时的余额，再解释成本差异。"
        )
    return output
