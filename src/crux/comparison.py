"""Measure observable differences against the strong single-agent control."""

from pathlib import Path

from .budget import load_budget
from .diagnostics import history
from .files import digest, encode, parse_json
from .ranking import replay
from .storage import Control, RunSpec, now, search_source, verify


def matched_baseline(path: Path, backend: str, budget: str | None = None) -> tuple[Path, RunSpec]:
    """Bind the comparison to the input and cost, keeping the search's answers private."""
    path = path.resolve()
    workspace, original, result = search_source(path, backend)
    trace = history(path, result)
    control = Control(run_id=path.name, manifest_sha256=trace.runs[-1]["manifest_sha256"],
                      reference_calls=len(trace.attempts))
    selected = load_budget(workspace, budget, backend) if budget is not None else original.budget
    return workspace, RunSpec.model_validate({
        **original.model_dump(), "workflow": "baseline", "control": control,
        "budget": selected, "created_at": now(),
    })


def measure(path: Path, workflow: str) -> tuple[RunSpec, dict]:
    path = path.resolve()
    result = verify(path)
    spec = RunSpec.model_validate(parse_json((path / "run.json").read_text("utf-8")))
    if result["status"] != "succeeded" or spec.workflow != workflow or result["workflow"] != workflow:
        raise ValueError(f"expected a completed {workflow} run")
    if workflow == "ideate":
        eligible = [d["target_id"] for d in result["decisions"] if d["outcome"] == "eligible"]
        if result["ranking"] != replay(eligible, result["matches"], spec.config.ranking):
            raise ValueError("ranking does not match saved decisions")
    initial = [h for h in result["hypotheses"] if h["id"] in result["initial_ids"]]
    sources = {e.id: e.source_id for e in spec.inputs.evidence}
    if len(initial) != spec.config.generation.initial_count:
        raise ValueError("incomplete initial candidate pool")
    return spec, {
        **history(path, result).metrics(), "run_id": path.name,
        "initial_candidates": len(initial),
        "distinct_sources_cited": len({sources[key] for h in initial
                                       for key in h["supporting_evidence"] + h["contradicting_evidence"]}),
        "expert_inputs": len(spec.seeds), "candidates": len(result["hypotheses"]),
        "children": sum(bool(h["parent_ids"]) for h in result["hypotheses"]),
        "exact_duplicates": len(result["duplicates"]), "reviews": len(result["reviews"]),
        "comparisons": len(result["matches"]), "debates": len(result["debates"]),
        "meta_reviews": len(result["meta_reviews"]), "skipped_matches": result["skipped_matches"],
        "eligible": len(eligible) if workflow == "ideate" else None, "stop": result.get("stop"),
    }


def compare(baseline: Path, ideate: Path) -> dict:
    a, solo = measure(baseline, "baseline")
    b, structured = measure(ideate, "ideate")
    exclude = {"question": {"project_id"}}
    data = a.inputs.model_dump(exclude=exclude)
    if (data != b.inputs.model_dump(exclude=exclude) or a.backend != b.backend or a.skills != b.skills
            or a.library != b.library or a.literature != b.literature
            or a.scientist != b.scientist or a.steering != b.steering
            or a.config != b.config):
        raise ValueError("comparison requires identical inputs, configuration and backend")
    if (a.control.run_id != structured["run_id"] or a.control.reference_calls != structured["calls"]
            or a.control.manifest_sha256 != digest((ideate / "manifest.json").read_bytes())):
        raise ValueError("baseline is paired with a different search snapshot")
    data.update(scientist=a.scientist.model_dump() if a.scientist else None,
                steering=a.steering.model_dump() if a.steering else None,
                library=a.library.manifest_sha256 if a.library else None,
                audit=a.literature["manifest_sha256"] if a.literature else None)
    return {
        "inputs_sha256": digest(encode(data)), "backend": a.backend,
        "limits": a.config.limits.model_dump(), "baseline": solo, "ideate": structured,
        "baseline_target": a.invocation_limit, "calls_matched": solo["calls"] == structured["calls"],
        "limitations": [
            "调用数含失败前序运行，复用任务只计一次。单次运行仍受原上限约束。",
            "调用次数相同不表示用量、费用或耗时相同。单智能体只接收自己的前一版草稿。",
            "引用数、候选数与 Elo 不衡量科学价值。研究结论须另行独立验证。",
        ],
    }
