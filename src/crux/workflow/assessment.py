"""One combined assessment or independent reviews aggregated after the batch."""

from ..adapters.base import Request
from ..engine import Engine, Job
from ..methods import guided
from ..models import Decision, Inputs, Record, Review, check_references

FOCUS = {
    "domain": "核查事实前提、研究空白、已有工作的接近程度和证据边界。",
    "method": "审查机制和方法是否合理，竞争解释能否区分，预测能否被推翻。",
    "experiment": "审查对照、资源、数据泄漏、评价指标与独立复现的可执行性。",
}


class ReviewBatch(Record):
    reviews: list[Review]


def review_job(inputs: Inputs, task_id: str, role: str, targets: dict, deps: tuple[str, ...],
               skills: dict[str, str] | None, advice: list[dict] | None = None):
    focus = (
        "综合领域证据、技术方法和实验设计，提出一份审查意见，说明各方面的依据与局限。"
        + "".join(FOCUS.values())
        if role == "solo" else FOCUS[role]
    )

    def check(batch: ReviewBatch) -> None:
        if sorted(r.target_id for r in batch.reviews) != sorted(targets):
            raise ValueError("review targets must exactly match the request")
        for review in batch.reviews:
            review.check_evidence(inputs.evidence_ids)
            check_references(review.nearest_work, inputs.evidence_ids)

    request = Request(
        id=task_id, kind="review", role=role,
        instructions=(
            focus + "逐项独立审查 targets 中的每个键，保持 target_id，每项恰好一次。"
            "三个引用列表都只填给定的证据 ID，nearest_work 无直接相关条目可留空。"
            "eligible 表示值得进一步研究，须有具体优点。可修正选 revise，严重错误选 reject，"
            "证据或权限不足选 blocked。非 eligible 须列明缺点。给出不确定性与明确下一步。"
            "每条反馈简明，避免以文采或篇幅判断。"
        ),
        data={**inputs.model_dump(), "targets": targets},
    )
    if advice:
        request.data["recheck"] = [{"id": row["id"], "recheck": row["recheck"]} for row in advice]
        request.instructions += "独立判断并按 recheck 复查上一轮的问题，不能直接采信建议。"
    return Job(guided(request, skills), ReviewBatch, check, deps)


def verdict_for(inputs: Inputs, reviews: list[dict], literature: dict | None = None) -> tuple[str, list[str]]:
    outcomes = {review["verdict"] for review in reviews}
    outcome = next(v for v in ("reject", "blocked", "revise", "eligible") if v in outcomes)
    reasons = [f"{item['role']}={item['verdict']}" for item in reviews]
    checked = {
        item.id for item in inputs.evidence
        if item.verification_status in ("fulltext_checked", "claim_verified")
    }
    if literature is not None:
        conflicted = {eid for p in literature["propositions"].values() if p["outcome"] == "conflict"
                      for eid in p["evidence_ids"]}
        checked -= conflicted
        checked &= {e.id for e in inputs.evidence if e.polarity in {"support", "contradict"}}
    if outcome == "eligible" and not any(
        checked.intersection(review["supporting_evidence"] + review["contradicting_evidence"])
        for review in reviews
    ):
        outcome = "blocked"
        reasons.append("缺少审查引用的已核对正文或主张的证据")
        if literature:
            reasons.append("冲突、背景和未知条目不能单独满足核查条件")
    return outcome, reasons


def decide(engine: Engine, target: str, reviews: list[dict]) -> Decision:
    outcome, reasons = verdict_for(engine.run.spec.inputs, reviews, engine.run.spec.literature)
    return Decision(
        id=f"D-{target}", target_id=target, inputs=[r["id"] for r in reviews],
        outcome=outcome, rationale="，".join(reasons), actor="crux",
        timestamp=max(engine.completed[r["task_id"]] for r in reviews),
    )


async def review_targets(
    engine: Engine, summary: dict, targets: dict, *, stage: str, roles: tuple[str, ...],
    dependencies: tuple[str, ...] = (), advice: list[dict] | None = None,
) -> tuple[str, ...]:
    jobs = [
        review_job(engine.run.spec.inputs, f"{stage}-{role}", role, targets,
                   dependencies, engine.run.spec.skills, advice) for role in roles
    ]
    batches = await engine.batch(jobs)
    by_target = {key: [] for key in targets}
    for job, batch in zip(jobs, batches, strict=True):
        for review in batch.reviews:
            review_id = f"{job.request.id}-{review.target_id}"
            record = dict(review.model_dump(), id=review_id, role=job.request.role, task_id=job.request.id)
            engine.run.record(f"reviews/{review_id}.json", record)
            summary["reviews"].append(record)
            by_target[review.target_id].append(record)
    for target, records in by_target.items():
        decision = decide(engine, target, records)
        engine.run.record(f"decisions/{decision.id}.json", decision.model_dump())
        summary["decisions"].append(decision.model_dump())
    return tuple(job.request.id for job in jobs)


async def assess(engine: Engine, summary: dict) -> None:
    question = engine.run.spec.inputs.question
    roles = ("solo",) if engine.run.spec.config.agent_mode == "single" else tuple(FOCUS)
    await review_targets(
        engine, summary, {question.id: question.model_dump()},
        stage="assess", roles=roles,
    )
