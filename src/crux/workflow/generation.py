"""Generation and evolution share one immutable, controller-owned hypothesis pool."""

from pydantic import Field

from ..adapters.base import Request
from ..engine import Engine, Job, remaining
from ..methods import guided
from ..models import Hypothesis, Proposal, Record
from .feedback import ResponseToAdvice
from .plan import materials, retrieve, scientist_input

GENERATE = {
    "literature": "综合已有文献证据，寻找相互冲突或解释不足的观测，提出可验证的新联系。",
    "debate": "模拟持不同立场的研究者对同一现象的质疑和回应，提出经反驳后仍有区分力的假设。",
    "assumptions": "从待解释现象逐步拆出可测试的中间前提，组合成具有差异预测的机制。",
    "expansion": "对照现有研究方向、已有候选和反馈，在尚未覆盖的区域提出独立的新机制。",
}
EVOLVE = {
    "grounding": "查找父假设的证据缺口，用给定材料补强或收缩主张，明确仍缺少的证据。",
    "feasibility": "修正失效前提，使机制一致、验证条件可实现且能排除竞争解释。",
    "inspiration": "借鉴父假设背后的原理，迁移到新的解释并给出与原方案不同的预测。",
    "combine": "组合两个父假设的互补机制，给出组合与每个单独机制不同的预测。",
    "simplify": "移除冗余前提，给出更简单且仍可证伪的机制和对照。",
    "alternative": "跳出原方案，另提能解释相同现象的机制，指出区分新旧机制的观测。",
}


class Proposals(Record):
    proposals: list[Proposal]


class Revisions(Proposals):
    responses: list[ResponseToAdvice]


class Draft(Proposals):
    review_notes: str
    search_queries: list[str] = Field(max_length=8)


async def single_agent(engine: Engine, summary: dict) -> None:
    """A single role revises its own draft with the same inputs and attempt budget."""
    spec = engine.run.spec
    count = spec.config.generation.initial_count
    summary["drafts"] = []
    queries = [spec.inputs.question.statement, *spec.inputs.question.scope]
    previous, deps = None, ()
    while remaining(engine) > 0:
        task = f"solo-{len(summary['drafts']) + 1}"
        retrieve(engine, summary, task, queries)
        job = propose(engine, summary, task, count, "solo", deps=deps, previous=previous)
        previous = await engine.execute(job)
        summary["drafts"].append({"task_id": task, "attempt": engine.completed_attempts[task],
                                  "review_notes": previous.review_notes})
        queries = previous.search_queries or queries
        deps = (task,)
    accept(engine, summary, job, previous, 0)
    summary["stop"] = "已按对照预算完成单智能体构思与自查"


def propose(engine: Engine, summary: dict, task_id: str, count: int, strategy: str, *,
            deps: tuple[str, ...] = (), parents: tuple[str, ...] = (),
            advice: list[dict] | None = None, focus: str | None = None, previous: Draft | None = None) -> Job:
    spec = engine.run.spec
    data = {**materials(engine, summary), "count": count}
    if parents:
        kind, action = "evolve", EVOLVE[strategy]
        pool = {h["id"]: h for h in summary["hypotheses"]}
        data.update(targets={k: pool[k] for k in parents}, parent_ids=list(parents),
                    feedback=[r for r in summary["reviews"] if r["target_id"] in parents],
                    expert_comments={k: summary["expert_comments"][k] for k in parents
                                     if k in summary["expert_comments"]})
    elif strategy == "solo":
        kind = "baseline"
        action = ("作为同一位独立研究者，自行构思、质疑、比较并修订候选，按建议优先级提交完整草稿。"
                  "有 previous_draft 时复核自己上一版的证据、前提及竞争解释。保留有效部分，替换重复"
                  "或站不住脚的候选。review_notes 概述改动依据和未解决的问题，search_queries "
                  "给出补检词。每次都要提交完整候选。")
        data.update(scientist_input(engine))
        data["remaining_attempts"] = remaining(engine)
        if previous:
            data["previous_draft"] = previous.model_dump()
    else:
        kind, action = "generate", GENERATE[strategy]
        if focus:
            data["focus"] = focus
            action += "优先围绕指定方向 focus 构思。"
        if spec.steering and spec.steering.prior_overview:
            data["prior_overview"] = spec.steering.prior_overview.model_dump()
            action += "参考前次综述的待查问题，寻找未覆盖的解释。不能把综述当作证据。"
        if strategy == "expansion":
            data["explored"] = [{k: h[k] for k in ("statement", "mechanism", "testable_predictions")}
                                for h in summary["hypotheses"]]
            if summary["meta_reviews"]:
                data["opportunities"] = summary["meta_reviews"][-1]["opportunities"]
    if advice:
        data["advice"] = advice
        action += "对 advice 每个编号恰好回应一次，说明采纳、搁置或拒绝的理由。可为探索新方向而保留异议。"
    if "passages" in data:
        action += "参考本地检索片段 passages，核对原文。不要把片段编号写入证据列表。"

    def check(batch: Proposals) -> None:
        if len(batch.proposals) != count:
            raise ValueError(f"expected {count} proposals")
        for idea in batch.proposals:
            idea.check_evidence(spec.inputs.evidence_ids)
        if advice and sorted(r.advice_id for r in batch.responses) != sorted(a["id"] for a in advice):
            raise ValueError("respond to each feedback ID exactly once")

    request = Request(
        id=task_id, kind=kind, role=strategy, data=data,
        instructions=action + f"给出恰好 {count} 个有实质差异的待检验假设。"
        "逐个写明关键前提、机制、竞争性解释、可区分的预测和明确的反证条件。"
        "候选正文不包含作者、任务号、父版本编号、审查意见或排名。"
        "支持与反对的证据列表仅填给定 ID，无对应证据留空。区分动机与已验证的结论。"
        "使用精炼中文，每个列表优先保留最关键的一两项。",
    )
    schema = Draft if kind == "baseline" else Revisions if advice else Proposals
    return Job(guided(request, spec.skills), schema, check, deps)


def admit(engine: Engine, summary: dict, proposal: Proposal, origin: str,
          parents: list[str]) -> tuple[str, bool]:
    key = f"H{len(summary['hypotheses']) + 1:03d}"
    idea = Hypothesis(**proposal.model_dump(), id=key, question_id=engine.run.spec.inputs.question.id,
                      parent_ids=parents).model_dump()
    # Only a complete duplicate can skip review. Same wording with a different
    # prediction or falsifier is still a different proposal.
    duplicate = next((h["id"] for h in summary["hypotheses"]
                      if all(h[k] == idea[k] for k in Proposal.model_fields)), None)
    engine.run.record(f"hypotheses/{key}.json", idea)
    summary["hypotheses"].append(idea)
    summary["origins"][key] = origin
    if duplicate:
        summary["duplicates"][key] = duplicate
    return key, duplicate is None


def contributed(engine: Engine, summary: dict) -> dict:
    spec = engine.run.spec
    fresh = {}
    for proposal in spec.scientist.hypotheses if spec.scientist else []:
        key, unique = admit(engine, summary, proposal, "scientist", [])
        if unique:
            fresh[key] = proposal.model_dump()
    for row in spec.steering.reviews if spec.steering else []:
        key, unique = admit(engine, summary, row.proposal, "steering", [])
        canonical = summary["duplicates"].get(key, key)
        summary["expert_comments"].setdefault(canonical, []).append(
            {"previous_id": row.target_id, "comment": row.comment})
        if unique:
            fresh[key] = row.proposal.model_dump()
    return fresh


def accept(engine: Engine, summary: dict, job: Job, batch: Proposals, step: int) -> dict:
    request = job.request
    parents = request.data.get("parent_ids", [])
    targets, children = {}, []
    for proposal in batch.proposals:
        key, unique = admit(engine, summary, proposal, request.id, parents)
        children.append(key)
        if unique:
            targets[key] = proposal.model_dump()
        if step == 0:
            summary["initial_ids"].append(key)
    if isinstance(batch, Revisions):
        record = {"task_id": request.id, "strategy": request.role, "children": children,
                  "parent_ids": parents, "round": step, "responses": [r.model_dump() for r in batch.responses]}
        engine.run.record(f"feedback/{request.id}.json", record)
        summary["feedback_responses"].append(record)
    return targets
