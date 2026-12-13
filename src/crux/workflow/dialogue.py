"""Mechanism comparisons and a two-sided, anonymized discussion. No voting here."""

from typing import Literal

from pydantic import Field

from ..adapters.base import Request
from ..engine import Engine, Job
from ..methods import guided
from ..models import Identifier, Proposal, Record, check_references


class Link(Record):
    source: Identifier
    neighbor: Identifier
    relation: Literal["overlap", "distinguishable", "uncertain", "unrelated"]
    mechanism: str = Field(max_length=600)
    observation: str = Field(max_length=600)


class Links(Record):
    links: list[Link]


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


async def graph(engine: Engine, summary: dict, step: int, fresh: set[str], deps: tuple[str, ...]):
    fields = ("statement", "mechanism", "testable_predictions", "falsification_conditions")
    vertices = {h["id"]: {k: h[k] for k in fields} for h in summary["hypotheses"]
                if h["id"] not in summary["duplicates"]}
    links = []
    if len(vertices) > 1:
        request = Request(
            id=f"graph-{step}", kind="proximity", role="proximity",
            instructions="对 fresh 中每个编号作为 source 各给一条关联，neighbor 选其他候选中最接近的一项。"
            "以机制和可区分的预测为依据。难以区分选 overlap，能区分选 distinguishable，"
            "信息不足选 uncertain，无可比机制选 unrelated。说明机制依据和区分观测。",
            data={**engine.run.spec.inputs.model_dump(), "targets": vertices, "fresh": sorted(fresh)},
        )

        def check(result: Links):
            if sorted(link.source for link in result.links) != sorted(fresh):
                raise ValueError("expected one graph link per new candidate")
            for link in result.links:
                if link.source == link.neighbor or link.neighbor not in vertices:
                    raise ValueError("invalid graph neighbor")

        response = await engine.execute(Job(guided(request, engine.run.spec.skills), Links, check, deps))
        links = [item.model_dump() for item in response.links]
        deps += (request.id,)
    graph_data = {"round": step, "vertices": list(vertices), "fresh": sorted(fresh), "links": links}
    summary["graphs"].append(graph_data)
    engine.run.record(f"graph/r{step}.json", graph_data)
    return deps


async def discuss(engine: Engine, step: int, a: dict, b: dict, deps: tuple[str, ...]):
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
                data={**spec.inputs.model_dump(), "targets": anonymous_pair(a, b), "turns": list(turns)},
            )
            answer = await engine.execute(Job(guided(req, spec.skills), Exchange, check, deps))
            turns.append({"role": role, "round": i, **answer.model_dump()})
            deps = (req.id,)
    return turns, deps
