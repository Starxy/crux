"""Generate, review and compare immutable candidates in small rounds."""

from ..adapters.base import Request
from ..engine import Engine, Job
from ..methods import guided
from ..models import Hypothesis, Pairwise, Proposal, Record, check_references
from ..ranking import normalized, replay, schedule, similarities
from .assessment import review_targets
from .feedback import ResponseToAdvice, summarize

ROUTES = ("机制与因果解释", "对照与测量误差", "边界条件与失败模式", "替代的简单解释")


class Proposals(Record):
    proposals: list[Proposal]


class Revisions(Proposals):
    responses: list[ResponseToAdvice]


class Comparison(Record):
    judgment: Pairwise


def propose(engine: Engine, task_id: str, count: int, role: str, *, parents: list[dict] | None = None,
            reviews: list[dict] | None = None, deps: tuple[str, ...] = (),
            advice: list[dict] | None = None) -> Job[Proposals]:
    inputs = engine.run.spec.inputs
    data = {**inputs.model_dump(), "count": count}
    if parents:
        kind = "generate" if role == "alternative" else "evolve"
        data.update(targets={p["id"]: p for p in parents}, feedback=reviews)
        if len(parents) > 1:
            data["parent_ids"] = [p["id"] for p in parents]
        action = {
            "revision": "结合给定父假设与独立审查，修改可检验机制或实验设计，明确如何排除竞争解释。",
            "simplify": "从父假设移除冗余前提，提出更简单且仍可证伪的机制和对照。",
            "combine": "组合两个父假设的互补机制，给出组合与每个单独机制不同的预测。",
            "alternative": "另提能解释相同现象的新机制，指出区分新机制与父假设的观测。",
        }[role]
        if advice:
            data["advice"] = advice
            action += "逐条回应 advice，每个 advice_id 恰好一次。说明本批改动采纳、搁置或拒绝的理由。"
    elif role == "solo":
        kind = "baseline"
        action = "独立完成整个研究构思，自行选择分析方法，充分比较并修订想法后，按建议优先级提交。"
    else:
        kind = "generate"
        action = f"独立构思，重点考虑{role}。"

    def check(batch: Proposals) -> None:
        if len(batch.proposals) != count:
            raise ValueError(f"expected {count} proposals")
        for idea in batch.proposals:
            idea.check_evidence(inputs.evidence_ids)
        if advice and sorted(r.advice_id for r in batch.responses) != sorted(a["id"] for a in advice):
            raise ValueError("respond to each feedback ID exactly once")

    request = Request(
        id=task_id, kind=kind, role=role, data=data,
        instructions=action + f"给出恰好 {count} 个有实质差异的待检验假设。"
        "逐个写明关键前提、机制、竞争性解释、可区分的预测和明确的反证条件。"
        "支持与反对的证据列表仅填给定 ID，无对应证据留空；区分动机与已验证的结论。"
        "使用精炼中文，每个列表优先保留最关键的一两项。",
    )
    return Job(guided(request, engine.run.spec.skills), Revisions if advice else Proposals, check, deps)


def accept_proposals(engine: Engine, summary: dict, job: Job, batch: Proposals) -> dict:
    targets = {}
    children = []
    data = job.request.data
    for proposal in batch.proposals:
        key = f"H{len(summary['hypotheses']) + 1:03d}"
        children.append(key)
        idea = Hypothesis(
            **proposal.model_dump(), id=key, question_id=engine.run.spec.inputs.question.id,
            parent_ids=list(data.get("targets", {})), status="proposed",
        ).model_dump()
        duplicate, related = similarities(summary["hypotheses"], idea)
        engine.run.record(f"hypotheses/{key}.json", idea)
        summary["hypotheses"].append(idea)
        summary["origins"][key] = job.request.id
        if duplicate:
            summary["duplicates"][key] = duplicate
        else:
            targets[key] = proposal.model_dump()
        if related:
            summary["similar"][key] = related
    if isinstance(batch, Revisions):
        record = {"task_id": job.request.id, "strategy": job.request.role, "children": children,
                  "parent_ids": list(data["targets"]), "round": summary["meta_reviews"][-1]["applies_to"],
                  "responses": [r.model_dump() for r in batch.responses]}
        engine.run.record(f"feedback/{job.request.id}.json", record)
        summary["feedback_responses"].append(record)
    return targets


def pair_job(engine: Engine, key: str, a: dict, b: dict, deps: tuple[str, ...]) -> Job[Comparison]:
    inputs = engine.run.spec.inputs
    config = engine.run.spec.config.ranking

    def check(response: Comparison) -> None:
        match = response.judgment
        if (match.candidate_a, match.candidate_b) != ("A", "B"):
            raise ValueError("unexpected pair labels")
        if match.winner == "abstain" and not config.allow_abstain:
            raise ValueError("abstention disabled")
        check_references(match.evidence_ids, inputs.evidence_ids)

    # No parent, author, score or review is visible to the pair judge.
    targets = {label: {k: idea[k] for k in Proposal.model_fields}
               for label, idea in (("A", a), ("B", b))}
    request = Request(
        id=key, kind="pairwise", role="judge",
        instructions=(
            "比较两个候选的可证伪性、可行性和潜在价值。不要按位置、篇幅或文采裁决。"
            "candidate_a 固定填 A，candidate_b 固定填 B。winner 用 a、b 或 tie。"
            + ("无法判断时用 abstain。" if config.allow_abstain else "")
            + "在 judgment 中只引用所给证据 ID，理由和不确定性分别限一句。"
        ),
        data={**inputs.model_dump(), "targets": targets},
    )
    return Job(guided(request, engine.run.spec.skills), Comparison, check, deps)


def select(summary: dict, count: int) -> list[str]:
    ordered = [entry["id"] for entry in summary["ranking"]["standings"]]
    # A repairable candidate can be revised without entering the tournament.
    ordered += [d["target_id"] for d in summary["decisions"] if d["outcome"] == "revise"]
    mechanisms = {idea["id"]: normalized(idea["mechanism"]) for idea in summary["hypotheses"]}
    chosen, deferred, seen = [], [], set()
    for key in ordered:
        (deferred if mechanisms[key] in seen else chosen).append(key)
        seen.add(mechanisms[key])
    return (chosen + deferred)[:count]


async def ideate(engine: Engine, summary: dict) -> None:
    spec = engine.run.spec
    gen, evo, rank = spec.config.generation, spec.config.evolution, spec.config.ranking
    summary.update(hypotheses=[], origins={}, duplicates={}, similar={}, matches=[], ranking={},
                   skipped_matches=[], selections=[])
    omissions = summary.get("parent", {}).get("omitted_matches", {})
    if spec.config.agent_mode == "single":
        job = propose(engine, "solo", gen.initial_count, "solo")
        accept_proposals(engine, summary, job, await engine.execute(job))
        return
    jobs = [
        propose(engine, f"generate-{i + 1}", gen.ideas_per_worker, ROUTES[i % len(ROUTES)])
        for i in range(gen.workers)
    ]
    advice = None
    if evo.feedback:
        summary.update(meta_reviews=[], feedback_responses=[])
    for step in range(evo.max_rounds + 1):
        batches = await engine.batch(jobs)
        fresh = {}
        for job, batch in zip(jobs, batches, strict=True):
            fresh.update(accept_proposals(engine, summary, job, batch))
        if not fresh:
            summary["stop"] = "本轮候选均重复"
            break
        reviews = await review_targets(
            engine, summary, fresh, stage=f"r{step}", roles=("domain", "method"),
            dependencies=tuple(job.request.id for job in jobs), advice=advice,
        )
        pool = {idea["id"]: idea for idea in summary["hypotheses"]}
        ids = [d["target_id"] for d in summary["decisions"] if d["outcome"] == "eligible"]
        offset = len(summary["matches"]) + len(summary["skipped_matches"])
        remaining = rank.max_matches - offset
        rounds_left = evo.max_rounds - step + 1
        quota = (remaining + rounds_left - 1) // rounds_left
        pairs = schedule(ids, set(fresh), quota, rank, step)
        judges, active = [], []
        for i, (a, b) in enumerate(pairs, start=1):
            key = f"M{offset + i:03d}"
            judge = pair_job(engine, key, pool[a], pool[b], reviews)
            if key in omissions:
                if omissions[key] != judge.key():
                    raise ValueError(f"cannot omit changed match: {key}")
                summary["skipped_matches"].append({"id": key, "candidate_a": a, "candidate_b": b})
                continue
            judges.append(judge)
            active.append((a, b))
        results = await engine.batch(judges)
        for job, (a, b), result in zip(judges, active, results, strict=True):
            match = dict(result.judgment.model_dump(), id=job.request.id, round=step,
                         candidate_a=a, candidate_b=b)
            engine.run.record(f"matches/{job.request.id}.json", match)
            summary["matches"].append(match)
        summary["ranking"] = replay(ids, summary["matches"], rank)
        if step == evo.max_rounds:
            break
        survivors = select(summary, evo.survivors)
        if not survivors:
            summary["stop"] = "没有可晋级或可修订的候选"
            break
        positions = {row["id"]: row for row in summary["ranking"]["standings"]}
        deps = reviews + tuple(job.request.id for job in judges)
        if evo.feedback:
            meta_id, advice = await summarize(engine, summary, step, deps)
            deps += (meta_id,)
        jobs = []
        for key in survivors:
            if key not in positions:
                reason = "可修订候选，未进入排序，仅据反馈修订"
            elif not positions[key]["played"]:
                reason = "合格但没有有效裁决，按固定顺序保留探索机会"
            else:
                reason = f"按相对排名与机制多样性选取，已裁决 {positions[key]['played']} 场"
            strategy = evo.strategies[len(summary["selections"]) % len(evo.strategies)]
            parents = [key]
            if strategy == "combine":
                others = [p for p in select(summary, len(pool)) if p != key]
                if others:
                    parents.append(others[0])
                else:
                    strategy = "simplify"
                    reason += "，没有第二项可用父假设，改为简化"
            summary["selections"].append({"round": step + 1, "parent_id": key, "reason": reason,
                                          "parent_ids": parents, "strategy": strategy})
            jobs.append(propose(
                engine, f"evolve-{step + 1}-{key}", evo.children_per_survivor, strategy,
                parents=[pool[p] for p in parents],
                reviews=[r for r in summary["reviews"] if r["target_id"] in parents],
                deps=deps, advice=advice,
            ))
