"""Deterministic scheduling with optional proximity and bounded follow-up debates."""

import itertools
import random

from ..adapters.base import Request
from ..engine import Engine, Job
from ..methods import guided
from ..models import Pairwise, Record, check_references
from ..ranking import neighbors, replay, schedule
from .dialogue import anonymous_pair, discuss, graph


class Comparison(Record):
    judgment: Pairwise


def pair_job(engine: Engine, key: str, a: dict, b: dict, deps: tuple[str, ...],
             turns: list[dict] | None = None) -> Job[Comparison]:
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
    targets = anonymous_pair(a, b)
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
    if turns:
        request.data["turns"] = turns
        request.instructions += "逐项核查质疑和答辩，区分可辨识的差异和未解决的证据缺口。"
    return Job(guided(request, engine.run.spec.skills), Comparison, check, deps)


def remaining(engine: Engine) -> int:
    # Count only the logical prefix, even on resume or reuse from a retry branch.
    return engine.limits.max_agent_invocations - sum(engine.completed_attempts.values())


def priority_pairs(ids: list[str], fresh: set[str], summary: dict, config, step: int):
    keys = list(ids)
    if config.shuffle_positions:
        random.Random(config.seed + step).shuffle(keys)
    if config.proximity == "mechanism":
        close = {frozenset((edge["source"], edge["neighbor"])) for g in summary.get("graphs", [])
                 for edge in g["links"] if edge["relation"] in ("overlap", "distinguishable")}
    else:
        close = {frozenset(pair) for pair in neighbors([h for h in summary["hypotheses"] if h["id"] in ids])}
    prior = summary["ranking"].get("standings", [])
    position = {p["id"]: i for i, p in enumerate(prior)}
    played = {frozenset((m["candidate_a"], m["candidate_b"])) for m in summary["matches"]}

    def score(pair):
        both = frozenset(pair)
        return (not both.intersection(fresh), both not in close, both in played,
                min(position.get(p, len(prior)) for p in pair))

    pairs = [pair for pair in itertools.combinations(keys, 2)
             if set(pair) & fresh or frozenset(pair) not in played]
    return sorted(pairs, key=score)


def dispute(matches: list[dict]) -> tuple[tuple[str, str] | None, str]:
    """Compare winners in original candidate space, never by display position."""
    outcomes = {}
    abstention = None
    for match in matches:
        a, b = match["candidate_a"], match["candidate_b"]
        pair = tuple(sorted((a, b)))
        if match["winner"] == "abstain":
            abstention = abstention or pair
        else:
            winner = {"a": a, "b": b, "tie": "tie"}[match["winner"]]
            if outcomes.setdefault(pair, winner) != winner:
                return pair, "disagreement"
    return (abstention, "abstention") if abstention else (None, "no_dispute")


async def tournament(engine: Engine, summary: dict, step: int, fresh: set[str],
                     reviews: tuple[str, ...]) -> tuple[tuple[str, ...], int | None]:
    config = engine.run.spec.config
    rank, evo = config.ranking, config.evolution
    controlled = rank.adaptive or rank.debate_rounds or rank.proximity == "mechanism"
    if controlled:
        summary.setdefault("schedules", [])
    if rank.proximity == "mechanism":
        summary.setdefault("graphs", [])
        reviews = await graph(engine, summary, step, fresh, reviews)
    if rank.debate_rounds:
        summary.setdefault("debates", [])
    pool = {idea["id"]: idea for idea in summary["hypotheses"]}
    ids = [d["target_id"] for d in summary["decisions"] if d["outcome"] == "eligible"]
    omissions = summary.get("parent", {}).get("omitted_matches", {})
    offset = len(summary["matches"]) + len(summary["skipped_matches"])
    left = rank.max_matches - offset
    rounds_left = evo.max_rounds - step + 1
    quota = (left + rounds_left - 1) // rounds_left
    available = remaining(engine)
    reserve = 0
    if rank.adaptive:
        # Keep slots for one revision and its two reviewers before optional comparisons.
        can_continue = ids or any(d["outcome"] == "revise" for d in summary["decisions"])
        if rounds_left > 1 and can_continue:
            reserve = 3 + int(evo.feedback) + int(rank.proximity == "mechanism")
        if not set(ids).intersection(fresh):
            quota = min(quota, 1)
        if rank.debate_rounds and quota == 2 and left >= 3:
            quota = 3
        quota = min(quota, max(0, available - reserve))
        pairs = priority_pairs(ids, fresh, summary, rank, step)
    else:
        pairs = schedule(ids, fresh, quota, rank, step)
    if pairs and (rank.adaptive or rank.debate_rounds):
        lead = pairs[0]
        pairs = [lead, lead[::-1]] + [p for p in pairs[1:] if p != lead[::-1]]
    pairs = pairs[:quota]
    # A disagreement can occur even when there is only one unique pair.
    possible = (rank.debate_rounds > 0 and quota >= 3 and len(pairs) >= 2
                and available - reserve >= 3 + rank.debate_rounds * 2)
    initial = min(len(pairs), quota - 1) if possible else len(pairs)
    if possible:
        initial = min(initial, available - reserve - 1 - rank.debate_rounds * 2)
    log = {"round": step, "eligible": ids, "available_calls": available, "reserve": reserve,
           "match_quota": quota, "order": [], "debate": "disabled" if not rank.debate_rounds else "insufficient_slots"}
    current, completed = [], []

    async def judge(batch, dependencies, turns=None):
        jobs, active = [], []
        for a, b in batch:
            key = f"M{offset + len(log['order']) + 1:03d}"
            job = pair_job(engine, key, pool[a], pool[b], dependencies, turns)
            log["order"].append({"id": key, "a": a, "b": b, "after_debate": bool(turns)})
            if key in omissions:
                if omissions[key] != job.key():
                    raise ValueError(f"cannot omit changed match: {key}")
                summary["skipped_matches"].append({"id": key, "candidate_a": a, "candidate_b": b})
                continue
            jobs.append(job)
            active.append((a, b))
        results = await engine.batch(jobs)
        for job, (a, b), result in zip(jobs, active, results, strict=True):
            match = dict(result.judgment.model_dump(), id=job.request.id, round=step,
                         candidate_a=a, candidate_b=b)
            engine.run.record(f"matches/{job.request.id}.json", match)
            summary["matches"].append(match)
            current.append(match)
            completed.append(job.request.id)

    await judge(pairs[:initial], reviews)
    if possible:
        pair, reason = dispute(current)
        log["debate"] = reason
        slots = remaining(engine) - reserve
        if pair and slots >= 1 + 2 * rank.debate_rounds:
            a, b = pair
            turns, deps = await discuss(engine, step, pool[a], pool[b], tuple(completed))
            rec = {"round": step, "candidate_a": a, "candidate_b": b, "trigger": reason,
                   "matches": [m["id"] for m in current if {m["candidate_a"], m["candidate_b"]} == set(pair)],
                   "turns": turns, "judge": f"M{offset + len(log['order']) + 1:03d}"}
            engine.run.record(f"debates/r{step}.json", rec)
            summary["debates"].append(rec)
            completed.extend(deps)
            await judge([pair], deps, turns)
        else:
            if pair:
                log["debate"] = "insufficient_slots"
            await judge(pairs[initial:initial + max(0, slots)], reviews)
    summary["ranking"] = replay(ids, summary["matches"], rank)
    allowed = None
    if controlled:
        if rank.adaptive and reserve:
            allowed = max(0, min(evo.survivors, remaining(engine) - reserve + 1))
        log.update(revision_limit=allowed, remaining_calls=remaining(engine))
        summary["schedules"].append(log)
        engine.run.record(f"schedule/r{step}.json", log)
    return reviews + tuple(completed), allowed
