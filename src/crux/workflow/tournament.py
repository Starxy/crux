"""Spend cheap comparisons on coverage and multi-turn debates on leaders."""

import itertools
import random

from ..adapters.base import Request
from ..engine import Engine, Job, remaining
from ..methods import guided
from ..models import Pairwise, Record, check_references
from ..ranking import replay
from .dialogue import anonymous_pair, discuss
from .plan import materials
from .proximity import pair_signals


class Comparison(Record):
    judgment: Pairwise


def pair_job(engine: Engine, summary: dict, key: str, a: dict, b: dict,
             deps: tuple[str, ...], turns: list[dict] | None = None) -> Job[Comparison]:
    spec = engine.run.spec

    def check(response: Comparison) -> None:
        match = response.judgment
        if (match.candidate_a, match.candidate_b) != ("A", "B"):
            raise ValueError("unexpected pair labels")
        check_references(match.evidence_ids, spec.inputs.evidence_ids)

    request = Request(
        id=key, kind="pairwise", role="ranking",
        instructions=(
            "依据研究计划比较两个候选的正确性、新颖性、可检验性与潜在价值。"
            "不要按位置、篇幅或文采裁决。candidate_a 固定填 A，candidate_b 固定填 B。"
            "winner 用 a、b 或 tie，无法判断时用 abstain。只引用所给证据 ID，说明理由和不确定性。"
        ),
        data={**materials(engine, summary), "targets": anonymous_pair(a, b)},
    )
    if turns:
        request.data["turns"] = turns
        request.instructions += "逐项核查质疑和答辩，区分可辨识的差异和未解决的证据缺口。"
    return Job(guided(request, spec.skills), Comparison, check, deps)


def priority_pairs(ids: list[str], fresh: set[str], summary: dict, seed: int,
                   signals: dict[frozenset[str], dict]) -> list[tuple[str, str]]:
    """Cover as many newcomers as possible before reusing a competitor."""
    keys = list(ids)
    random.Random(seed).shuffle(keys)
    previous = {row["id"]: i for i, row in enumerate(summary["ranking"]["standings"])}
    ratings = {row["id"]: row["elo"] for row in summary["ranking"]["standings"]}
    played = {frozenset((m["candidate_a"], m["candidate_b"])): (m["candidate_b"], m["candidate_a"])
              for m in summary["matches"]}
    untried = set(ids) - {key for pair in played for key in pair}

    def priority(pair):
        both = frozenset(pair)
        a, b = pair
        distance = abs(ratings[a] - ratings[b]) if a in ratings and b in ratings else 0
        hint = signals.get(both, {})
        relations = hint.get("relations", [])
        proximity = (-1 if {"overlap", "distinguishable"}.intersection(relations)
                     else 1 if "unrelated" in relations else 0)
        return (-len(both & fresh), -len(both & untried), proximity, both in played, distance,
                -(hint.get("jaccard") or 0),
                min(previous.get(p, len(previous)) for p in pair))

    # A batch of two matches can cover four ideas. A simple sorted prefix may
    # instead pair one idea against everyone, leaving the last idea untested.
    pairs = sorted((played.get(frozenset(pair), pair) for pair in itertools.combinations(keys, 2)),
                   key=priority)
    covered, first, rest = set(), [], []
    for pair in pairs:
        if covered.isdisjoint(pair):
            first.append(pair)
            covered.update(pair)
        else:
            rest.append(pair)
    # With an odd pool one idea remains. Pick its best opponent.
    if rest and len(covered) < len(ids):
        i = next(i for i, pair in enumerate(rest) if not covered.issuperset(pair))
        first.append(rest.pop(i))
    return first + rest


def leaders(standings: list[dict], matches: list[dict]) -> tuple[str, str]:
    a, b = (row["id"] for row in standings[:2])
    for match in reversed(matches):
        if {match["candidate_a"], match["candidate_b"]} == {a, b}:
            return match["candidate_b"], match["candidate_a"]
    return a, b


async def tournament(engine: Engine, summary: dict, step: int, fresh: set[str],
                     reviews: tuple[str, ...], *, reserve: int, rounds_left: int) -> tuple[str, ...]:
    rank = engine.run.spec.config.ranking
    pool = {idea["id"]: idea for idea in summary["hypotheses"]}
    ids = [d["target_id"] for d in summary["decisions"] if d["outcome"] == "eligible"]
    omissions = summary.get("parent", {}).get("omitted_matches", {})
    offset = len(summary["matches"]) + len(summary["skipped_matches"])
    left = rank.max_matches - offset
    available = remaining(engine)
    quota = min((left + rounds_left - 1) // rounds_left, max(0, available - reserve))
    signals = pair_signals(summary["graphs"])
    pairs = priority_pairs(ids, fresh, summary, rank.seed + step, signals)
    if len(pairs) == 1:
        pairs.append(pairs[0][::-1])
    quota = min(quota, len(pairs))
    debate_cost = 2 * rank.debate_rounds
    later = 1 + debate_cost if rounds_left > 1 and left > quota else 0
    has_seed = quota > 1 or any(row["played"] for row in summary["ranking"]["standings"])
    debate = bool(quota and rank.debate_rounds and has_seed
                  and available >= reserve + quota + debate_cost + later)
    log = {"round": step, "eligible": ids, "available_calls": available, "reserve": reserve,
           "match_quota": quota, "order": [], "debate": "not_scheduled"}
    completed = []

    async def judge(batch, dependencies, turns=None):
        jobs, active = [], []
        for a, b in batch:
            key = f"M{offset + len(log['order']) + 1:03d}"
            job = pair_job(engine, summary, key, pool[a], pool[b], dependencies, turns)
            log["order"].append({"id": key, "a": a, "b": b, "after_debate": bool(turns),
                                 "fresh": [k for k in (a, b) if k in fresh],
                                 "proximity": signals[frozenset((a, b))]})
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
            completed.append(job.request.id)
        summary["ranking"] = replay(ids, summary["matches"], rank)

    initial = quota - int(debate)
    await judge(pairs[:initial], reviews)
    if debate:
        standings = [row for row in summary["ranking"]["standings"] if row["played"]]
        slots = remaining(engine) - reserve
        if slots >= debate_cost + 1 and len(standings) >= 2:
            a, b = leaders(standings, summary["matches"])
            log["debate"] = "top_ranked"
            turns, deps = await discuss(engine, step, pool[a], pool[b], reviews + tuple(completed), summary)
            record = {"round": step, "candidate_a": a, "candidate_b": b, "trigger": log["debate"],
                      "prior_standings": standings[:2], "turns": turns,
                      "judge": f"M{offset + initial + 1:03d}"}
            engine.run.record(f"debates/r{step}.json", record)
            summary["debates"].append(record)
            completed.extend(deps)
            await judge([(a, b)], deps, turns)
        elif slots >= 1:
            log["debate"] = "insufficient_slots_or_unranked"
            await judge(pairs[initial:quota], reviews)
    log["remaining_calls"] = remaining(engine)
    summary["schedules"].append(log)
    engine.run.record(f"schedule/r{step}.json", log)
    return reviews + tuple(completed)
