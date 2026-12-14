"""A two-sided, anonymized discussion. No voting here."""

from typing import Literal

from pydantic import Field

from ..adapters.base import Request
from ..engine import Engine, Job
from ..methods import guided
from ..models import Identifier, Proposal, Record, check_references
from .plan import materials


class Argument(Record):
    candidate: Literal["A", "B"]
    argument: str = Field(max_length=600)
    observation: str = Field(max_length=600)
    evidence_ids: list[Identifier]


class Exchange(Record):
    arguments: list[Argument]


def anonymous_pair(a: dict, b: dict) -> dict:
    return {label: {k: idea[k] for k in Proposal.model_fields}
            for label, idea in (("A", a), ("B", b))}


async def discuss(engine: Engine, step: int, a: dict, b: dict, deps: tuple[str, ...], summary: dict):
    spec = engine.run.spec
    turns = []

    def check(answer: Exchange):
        if sorted(item.candidate for item in answer.arguments) != ["A", "B"]:
            raise ValueError("address both candidates once")
        for item in answer.arguments:
            check_references(item.evidence_ids, spec.inputs.evidence_ids)

    for i in range(1, spec.config.ranking.debate_rounds + 1):
        for role, action in (("challenge", "逐项质疑最关键的薄弱前提，避免重复已解决的问题。"),
                             ("reply", "逐项回应刚才的质疑，交代剩余疑点，允许承认缺失证据。")):
            req = Request(
                id=f"{role}-{step}-{i}", kind=role, role=role,
                instructions=action + "对 A、B 各一次，列出能改变判断的观测。证据仅填给定 ID。不要投票。",
                data={**materials(engine, summary), "targets": anonymous_pair(a, b), "turns": list(turns)},
            )
            answer = await engine.execute(Job(guided(req, spec.skills), Exchange, check, deps))
            turns.append({"role": role, "round": i, **answer.model_dump()})
            deps = (req.id,)
    return turns, deps
