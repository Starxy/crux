"""Proximity hints and incremental pairwise text similarity. Neither decides eligibility."""

from itertools import combinations
from typing import Literal

from pydantic import Field

from ..adapters.base import Request
from ..engine import Engine, Job
from ..literature.retrieval import terms
from ..methods import guided
from ..models import Identifier, Record
from ..ranking import clusters
from .plan import materials


class Link(Record):
    source: Identifier
    neighbor: Identifier
    relation: Literal["overlap", "distinguishable", "uncertain", "unrelated"]
    mechanism: str = Field(max_length=600)
    observation: str = Field(max_length=600)


class Links(Record):
    links: list[Link]


def similarities(vertices: dict, fresh: set[str]) -> list[dict]:
    """Each distinct pair occurs once, in the round when its newer member joins."""
    tokens = {
        k: terms(" ".join([v["mechanism"], *v["testable_predictions"], *v["falsification_conditions"]]))
        for k, v in vertices.items()
    }
    scores = []
    for a, b in combinations(vertices, 2):
        if a not in fresh and b not in fresh:
            continue
        left, right = tokens[a], tokens[b]
        score = round(len(left & right) / len(left | right), 6) if left and right else None
        scores.append({"a": a, "b": b, "jaccard": score})
    return scores


def pair_signals(graphs: list[dict]) -> dict[frozenset[str], dict]:
    signals = {}
    for graph in graphs:
        for row in graph["similarities"]:
            signals[frozenset((row["a"], row["b"]))] = {"jaccard": row["jaccard"], "relations": []}
        for edge in graph["links"]:
            key = frozenset((edge["source"], edge["neighbor"]))
            signals[key]["relations"].append(edge["relation"])
    return signals


def graph_job(engine: Engine, summary: dict, step: int, fresh: set[str], deps: tuple[str, ...]):
    fields = ("statement", "mechanism", "testable_predictions", "falsification_conditions")
    vertices = {h["id"]: {k: h[k] for k in fields} for h in summary["hypotheses"]
                if h["id"] not in summary["duplicates"]}
    job = None
    if len(vertices) > 1:
        request = Request(
            id=f"graph-{step}", kind="proximity", role="proximity",
            instructions="对 fresh 中每个编号作为 source 各给一条关联，neighbor 选其他候选中最接近的一项。"
            "以机制和可区分的预测为依据。难以区分选 overlap，能区分选 distinguishable，"
            "信息不足选 uncertain，无可比机制选 unrelated。说明机制依据和区分观测。",
            data={**materials(engine, summary), "targets": vertices, "fresh": sorted(fresh)},
        )

        def check(result: Links):
            if sorted(link.source for link in result.links) != sorted(fresh):
                raise ValueError("expected one graph link per new candidate")
            for link in result.links:
                if link.source == link.neighbor or link.neighbor not in vertices:
                    raise ValueError("invalid graph neighbor")

        job = Job(guided(request, engine.run.spec.skills), Links, check, deps)
    return job, {"round": step, "vertices": list(vertices), "fresh": sorted(fresh), "links": [],
                 "similarities": similarities(vertices, fresh)}


def save_graph(engine: Engine, summary: dict, graph_data: dict, response: Links | None):
    if response:
        graph_data["links"] = [item.model_dump() for item in response.links]
    summary["graphs"].append(graph_data)
    graph_data["clusters"] = clusters(graph_data["vertices"], summary["graphs"])
    engine.run.record(f"graph/r{graph_data['round']}.json", graph_data)
