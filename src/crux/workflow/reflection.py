"""Co-Scientist reflection: screen, ground observations and verify assumptions."""

from typing import Literal

from pydantic import Field

from ..adapters.base import Request
from ..engine import Engine, Job
from ..methods import guided
from ..models import Decision, Identifier, Inputs, Record, Review, check_references
from .plan import materials, retrieve
from .proximity import graph_job, save_graph


class ReviewBatch(Record):
    reviews: list[Review]


class Observation(Record):
    source: Literal["evidence", "passage"]
    source_id: Identifier
    phenomenon: str
    comparative_explanation: str


class PassageCheck(Record):
    passage_id: Identifier
    excerpt: str = Field(min_length=12, max_length=400)
    relation: Literal["support", "contradict", "context", "unknown"]
    rationale: str


class Recheck(Record):
    advice_id: Identifier
    finding: Literal["resolved", "unresolved", "not_applicable", "uncertain"]
    rationale: str


class GroundedReview(Review):
    novelty: Literal["covered", "differentiated", "uncertain"]
    novelty_basis: str
    observations: list[Observation]
    passage_checks: list[PassageCheck] = Field(max_length=6)
    rechecks: list[Recheck] = Field(max_length=5)


class LiteratureReviews(Record):
    reviews: list[GroundedReview]


class Subpremise(Record):
    claim: str
    assessment: Literal["plausible", "invalid", "uncertain"]
    rationale: str
    evidence_ids: list[Identifier]


class PremiseCheck(Record):
    index: int = Field(ge=1)
    essential: bool
    parts: list[Subpremise] = Field(min_length=1)


class DeepReview(Review):
    premise_checks: list[PremiseCheck] = Field(min_length=1)
    simulation: list[str] = Field(min_length=1)
    failure_scenario: str


class VerificationReviews(Record):
    reviews: list[DeepReview]


STRATEGIES = {
    "initial": (ReviewBatch, "快速检查目标一致性、明显的逻辑错误、重复和安全伦理风险。"
                "初筛不检索，不填写任何引用。仅在可进入详审时选 eligible。"),
    "full": (LiteratureReviews, "对照给定资料审查科学依据、正确性和新颖性。明确哪些部分已有覆盖、"
             "哪些有可检验的差异，缺资料标 uncertain。列出待解释的观测，并比较该假设与已有解释。"
             "没有合适的已知观测时 observations 留空。每项观测的 source_id 须对应 evidence 的编号"
             "或本候选 passage_checks 已核对的 passage_id。nearest_work 只填写最相近的摘记 ID。"
             "在 passage_checks 中核对本地检索片段 passages，逐字摘取 12–400 字及其关系和依据。"
             "没有相关片段则留空。片段编号不能写入证据列表。"
             "rechecks 对每个 recheck 编号独立判断是否已解决，没有复查项则留空。"),
    "deep": (VerificationReviews, "逐项拆解 assumptions 的所有前提，按原顺序从 1 编号。"
             "标出该前提是否必需，将其拆为独立可核查的子前提，评估每项并解释理由与证据。"
             "明确区分未知和错误。必要前提不成立应拒绝，可修正的缺陷选 revise。"
             "分步推演拟议机制或验证方案，列出预期现象、可能的失败情形，不把推演当成真实结果。"),
}


def reflection_job(engine, summary, role, step, targets, deps, advice):
    spec = engine.run.spec
    schema, focus = STRATEGIES[role]
    data = materials(engine, summary)
    if role == "initial":
        data["evidence"] = []
        data.pop("passages", None)
        targets = {key: {k: v for k, v in item.items() if not k.endswith("_evidence")}
                   for key, item in targets.items()}
    if advice:
        data["recheck"] = [{"id": row["id"], "recheck": row["recheck"]} for row in advice]
        focus += "独立复核 recheck 中的共性问题，不直接采信先前意见。"
    if comments := {k: v for k, v in summary.get("expert_comments", {}).items() if k in targets}:
        data["expert_comments"] = comments
        focus += "核对研究者意见，不得直接据此认定成立。"
    request = Request(
        id=f"r{step}-{role}", kind="review", role=role,
        instructions=focus + "严格按 targets 的键逐项审查，每项恰好一次。"
        "只填写材料中的证据 ID，无依据留空。值得继续研究且有具体优点选 eligible，"
        "可修正选 revise，严重错误选 reject，证据或权限不足选 blocked。"
        "不通过须给出缺点。区分推断、已知事实和待证实的预测。",
        data={**data, "targets": targets},
    )

    def check(batch):
        if sorted(r.target_id for r in batch.reviews) != sorted(targets):
            raise ValueError("review targets must exactly match the request")
        known = set() if role == "initial" else spec.inputs.evidence_ids
        for review in batch.reviews:
            review.check_evidence(known)
            check_references(review.nearest_work, known)
            if isinstance(review, GroundedReview):
                if sorted(r.advice_id for r in review.rechecks) != sorted(a["id"] for a in advice or []):
                    raise ValueError("recheck each feedback ID exactly once")
                cited = {c.passage_id for c in review.passage_checks}
                for observation in review.observations:
                    check_references([observation.source_id], known if observation.source == "evidence" else cited)
                for citation in review.passage_checks:
                    passage = data.get("passages", {}).get(citation.passage_id)
                    if not passage or citation.excerpt not in passage["text"]:
                        raise ValueError("excerpt absent from the retrieved passage")
            if isinstance(review, DeepReview):
                assumptions = targets[review.target_id]["assumptions"]
                if sorted(c.index for c in review.premise_checks) != list(range(1, len(assumptions)+1)):
                    raise ValueError("check every assumption exactly once")
                for premise in review.premise_checks:
                    for part in premise.parts:
                        check_references(part.evidence_ids, known)

    return Job(guided(request, spec.skills), schema, check, deps)


async def reflect(engine: Engine, summary: dict, fresh: dict, step: int,
                  deps: tuple[str, ...], advice: list[dict] | None) -> tuple[str, ...]:
    by_target = {key: [] for key in fresh}
    screen = reflection_job(engine, summary, "initial", step, fresh, deps, advice)
    initial = await engine.execute(screen)
    save_reviews(engine, summary, by_target, screen, initial)
    passed = {r.target_id: fresh[r.target_id] for r in initial.reviews if r.verdict == "eligible"}
    if passed:
        retrieve(engine, summary, f"review-{step}",
                 [item["statement"] + " " + item["mechanism"] for item in passed.values()]
                 + summary["research_plan"]["search_queries"])
    checked = (screen.request.id,)
    jobs = [reflection_job(engine, summary, role, step, passed, checked, advice)
            for role in ("full", "deep")] if passed else []
    # Nearest-neighbor analysis does not need review verdicts. Share the bounded
    # worker pool, then commit in submission order, independent of completion order.
    job, data = graph_job(engine, summary, step, set(fresh), deps)
    if job:
        jobs.append(job)
    results = await engine.batch(jobs)
    for task, batch in zip(jobs, results, strict=True):
        if task.request.kind == "review":
            save_reviews(engine, summary, by_target, task, batch)
    save_graph(engine, summary, data, results[-1] if job else None)
    save_decisions(engine, summary, by_target)
    return checked + tuple(task.request.id for task in jobs)


def verdict_for(inputs: Inputs, reviews: list[dict], literature: dict | None = None, *,
                require_novelty: bool = False) -> tuple[str, list[str]]:
    outcomes = {review["verdict"] for review in reviews}
    outcome = next(v for v in ("reject", "blocked", "revise", "eligible") if v in outcomes)
    reasons = [f"{item['role']}={item['verdict']}" for item in reviews]
    for review in reviews:
        for premise in review.get("premise_checks", []):
            if any(part["assessment"] == "invalid" for part in premise["parts"]):
                if premise["essential"]:
                    outcome = "reject"
                elif outcome == "eligible":
                    outcome = "revise"
                reasons.append(f"前提 {premise['index']} 有不成立的子前提")
    checked = {
        item.id for item in inputs.evidence
        if item.verification_status in ("fulltext_checked", "claim_verified")
        and item.polarity in {"support", "contradict"}
    }
    if literature is not None:
        conflicted = {eid for p in literature["propositions"].values() if p["outcome"] == "conflict"
                      for eid in p["evidence_ids"]}
        checked -= conflicted
    # When the scientist provides an evidence set, retrieved text must not bypass
    # its conflicting or unverified entries. A library alone requires a located
    # passage with an explicit judgment, which still needs human confirmation.
    anchored = not inputs.evidence and any(
        hit["relation"] in {"support", "contradict"}
        for review in reviews for hit in review.get("passage_checks", [])
    )
    if outcome == "eligible" and not anchored and not any(
        checked.intersection(review["supporting_evidence"] + review["contradicting_evidence"])
        for review in reviews
    ):
        outcome = "blocked"
        reasons.append("缺少审查引用的有效正文或主张证据，冲突、背景和未知条目不能单独满足核查条件")
    if anchored:
        reasons.append("已定位原文，支持关系仅为模型意见，待人工核实")
    if require_novelty and outcome == "eligible":
        full = next(r for r in reviews if r["role"] == "full")
        if full["novelty"] == "covered":
            outcome = "revise"
            reasons.append("已有工作覆盖当前主张，需要提出可检验的新差异")
        elif full["novelty"] != "differentiated" or not (
            checked.intersection(full["nearest_work"]) or any(
                h["relation"] != "unknown" for h in full["passage_checks"]
            )
        ):
            outcome = "blocked"
            reasons.append("研究者要求新颖性，尚缺有来源的差异依据")
    return outcome, reasons


def decide(engine: Engine, target: str, reviews: list[dict]) -> Decision:
    spec = engine.run.spec
    outcome, reasons = verdict_for(spec.inputs, reviews, spec.literature,
                                   require_novelty=bool(spec.scientist and spec.scientist.require_novelty))
    return Decision(
        id=f"D-{target}", target_id=target, inputs=[r["id"] for r in reviews],
        outcome=outcome, rationale="，".join(reasons), actor="crux",
        timestamp=max(engine.completed[r["task_id"]] for r in reviews),
    )


def save_reviews(engine, summary, by_target, job, batch):
    for review in batch.reviews:
        review_id = f"{job.request.id}-{review.target_id}"
        record = dict(review.model_dump(), id=review_id, role=job.request.role, task_id=job.request.id)
        engine.run.record(f"reviews/{review_id}.json", record)
        summary["reviews"].append(record)
        by_target[review.target_id].append(record)


def save_decisions(engine, summary, by_target):
    for target, records in by_target.items():
        decision = decide(engine, target, records)
        engine.run.record(f"decisions/{decision.id}.json", decision.model_dump())
        summary["decisions"].append(decision.model_dump())
