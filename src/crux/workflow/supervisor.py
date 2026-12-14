"""One bounded Co-Scientist loop. Scheduling decisions are deterministic on replay."""

from collections import Counter

from ..engine import Engine, remaining
from ..storage import RunSpec
from .feedback import summarize
from .generation import accept, contributed, propose, single_agent
from .plan import plan_search, retrieve, synthesize
from .reflection import reflect
from .tournament import tournament

# One feedback synthesis, one new batch, screen, full review, verification and graph.
MIN_NEXT_ROUND = 6
OVERVIEW = 1


def initial_state(spec: RunSpec) -> dict:
    result = {
        "workflow": spec.workflow, "backend": spec.backend,
        "hypotheses": [], "initial_ids": [], "origins": {}, "duplicates": {}, "expert_comments": {},
        "reviews": [], "decisions": [], "matches": [], "skipped_matches": [], "selections": [],
        "graphs": [], "schedules": [], "debates": [], "meta_reviews": [], "feedback_responses": [],
        "memory": [], "retrievals": [], "ranking": {"standings": [], "pairs_judged": 0, "pairs_possible": 0,
                                  "disagreements": []},
    }
    if spec.budget:
        result["budget"] = spec.budget.model_dump()
    if spec.steering:
        result["continued_from"] = spec.steering.run_id
    return result


def parent_order(summary: dict) -> list[str]:
    """Prefer leaders from distinct clusters. Repairs never enter Elo directly."""
    cluster = {key: i for i, group in enumerate(summary["graphs"][-1]["clusters"]) for key in group}
    top, deferred, seen = [], [], set()
    for row in summary["ranking"]["standings"]:
        key = row["id"]
        (deferred if cluster[key] in seen else top).append(key)
        seen.add(cluster[key])
    repairs = [d["target_id"] for d in summary["decisions"] if d["outcome"] == "revise"]
    return top + deferred + repairs


def statistics(summary: dict) -> dict:
    outcomes = {d["target_id"]: d["outcome"] for d in summary["decisions"]}
    sources = {name: {"total": 0, "eligible": 0} for name in ("generation", "evolution", "scientist")}
    for h in summary["hypotheses"]:
        key = h["id"]
        group = ("scientist" if summary["origins"][key] in {"scientist", "steering"}
                 else "evolution" if h["parent_ids"] else "generation")
        sources[group]["total"] += 1
        sources[group]["eligible"] += int(outcomes.get(key) == "eligible")
    return {
        "hypotheses": len(summary["hypotheses"]), "duplicates": len(summary["duplicates"]),
        "awaiting_review": len(summary["hypotheses"]) - len(summary["duplicates"]) - len(outcomes),
        "decisions": dict(Counter(outcomes.values())), "sources": sources,
        "matches": len(summary["matches"]), "pairs_judged": summary["ranking"]["pairs_judged"],
        "leaders": summary["ranking"]["standings"][:5],
    }


def allocate(engine: Engine, summary: dict, step: int, stats: dict) -> tuple[list[dict], str]:
    """Balance exploration against refinement using observed eligibility, not truth labels."""
    config = engine.run.spec.config
    evo, rank = config.evolution, config.ranking
    if step >= evo.max_rounds:
        return [], "已达计划轮次"
    ordered = parent_order(summary)
    if not ordered:
        return [], "没有可晋级或可修订的候选"
    free = remaining(engine) - OVERVIEW - MIN_NEXT_ROUND
    if free < 0:
        return [], "剩余调用不足以生成并复审新候选"
    left = rank.max_matches - len(summary["matches"]) - len(summary["skipped_matches"])
    # Keep capacity for a final tournament and later rounds before extra authors.
    later = (evo.max_rounds - step - 1) * MIN_NEXT_ROUND
    matches = left + (2 * rank.debate_rounds if left else 0)
    slots = 1 + max(0, free - later - matches)
    sources = stats["sources"]
    generated, evolved = sources["generation"], sources["evolution"]
    stalled = (evolved["total"] > 0 and generated["total"] > 0 and
               evolved["eligible"] * generated["total"] < generated["eligible"] * evolved["total"])
    # A poor child yield can shift a scarce slot to a fresh line of inquiry.
    expand = config.generation.expand and (slots > 1 or stalled)
    selected = ordered[:min(evo.survivors, slots - int(expand))]
    decisions = {d["target_id"]: d["outcome"] for d in summary["decisions"]}
    planned = []
    for key in selected:
        index = len(summary["selections"]) + len(planned)
        strategy = evo.strategies[index % len(evo.strategies)]
        parents = [key]
        reason = ("可修订候选，未进入排序" if decisions[key] == "revise"
                  else "按相对排名和机制簇分配修订机会")
        if strategy == "combine":
            other = next((k for k in ordered if k != key and decisions[k] == "eligible"), None)
            if other:
                parents.append(other)
            else:
                strategy, reason = "simplify", "缺少合格的第二项父假设，改为简化"
        planned.append({"round": step + 1, "strategy": strategy, "parent_ids": parents,
                        "task_id": f"evolve-{step+1}-{key}", "reason": reason})
    if expand:
        reason = "演化候选的合格比例低于新生成候选，探索其他机制" if stalled else "保留独立探索机会"
        planned.append({"round": step + 1, "strategy": "expansion", "parent_ids": [],
                        "task_id": f"expand-{step+1}", "reason": reason})
    return planned, "继续探索"


def snapshot(engine: Engine, summary: dict, step: int, queue: list[dict], reason: str, stats: dict):
    record = {"round": step, **stats, "remaining_calls": remaining(engine),
              "next_tasks": queue, "decision": reason}
    summary["memory"].append(record)
    engine.run.record(f"memory/r{step}.json", record)


async def explore(engine: Engine, summary: dict) -> None:
    spec = engine.run.spec
    gen, evo = spec.config.generation, spec.config.evolution
    if spec.workflow == "baseline":
        await single_agent(engine, summary)
        return

    plan = await plan_search(engine, summary)
    retrieve(engine, summary, "plan", summary["research_plan"]["search_queries"])
    areas = summary["research_plan"]["focus_areas"]
    jobs = [
        propose(engine, summary, f"generate-{i + 1}", gen.ideas_per_worker,
                gen.strategies[i % len(gen.strategies)], deps=(plan,), focus=areas[i % len(areas)])
        for i in range(gen.workers)
    ]
    advice = None
    fresh = contributed(engine, summary)
    for step in range(evo.max_rounds + 1):
        batches = await engine.batch(jobs)
        for job, batch in zip(jobs, batches, strict=True):
            fresh.update(accept(engine, summary, job, batch, step))
        deps = tuple(job.request.id for job in jobs)
        if not fresh:
            summary["stop"] = "本轮候选均重复"
            snapshot(engine, summary, step, [], summary["stop"], statistics(summary))
            break
        deps = await reflect(engine, summary, fresh, step, deps, advice)
        can_continue = (step < evo.max_rounds and remaining(engine) >= MIN_NEXT_ROUND + OVERVIEW
                        and any(d["outcome"] in {"eligible", "revise"} for d in summary["decisions"]))
        reserve = OVERVIEW + (MIN_NEXT_ROUND if can_continue else 0)
        deps = await tournament(engine, summary, step, set(fresh), deps, reserve=reserve,
                                rounds_left=evo.max_rounds - step + 1 if can_continue else 1)
        stats = statistics(summary)
        queue, reason = allocate(engine, summary, step, stats)
        snapshot(engine, summary, step, queue, reason, stats)
        if not queue:
            summary["stop"] = reason
            break
        meta_id, advice = await summarize(engine, summary, step, deps)
        retrieve(engine, summary, f"expand-{step+1}",
                 [row["search_query"] for row in summary["meta_reviews"][-1]["opportunities"]] +
                 [row["issue"] + " " + row["action"] for row in advice] +
                 [h["mechanism"] for h in summary["hypotheses"]
                  if any(h["id"] in row["parent_ids"] for row in queue)])
        summary["selections"].extend(queue)
        jobs = [propose(engine, summary, row["task_id"],
                        evo.children_per_survivor if row["parent_ids"] else gen.ideas_per_worker,
                        row["strategy"], parents=tuple(row["parent_ids"]),
                        deps=deps + (meta_id,), advice=advice) for row in queue]
        fresh = {}
    await synthesize(engine, summary, deps)
