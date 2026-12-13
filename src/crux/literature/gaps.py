"""Trace proposed limitations and prior art to checked passages. Never certify novelty."""

from typing import Literal

from pydantic import Field

from ..models import Identifier, Nonempty, Record, check_references
from .audit import claim_key
from .documents import Collection


class Contrast(Record):
    evidence: Identifier
    relation: Literal["covered", "partial", "different", "counterexample", "unclear"]
    rationale: str = Field(max_length=1000)


class Question(Record):
    id: Identifier
    limitation: str
    origin: Literal["reported", "inferred"]
    basis: list[Identifier] = Field(min_length=1)
    scope: str
    contribution: str
    comparisons: list[Contrast] = Field(min_length=1)
    question: str
    test: str
    falsifier: str
    follow_up: Nonempty
    reviewer: Identifier
    reviewer_kind: Literal["agent", "human"]


def anchored(row: dict) -> bool:
    return bool(row["anchors"]) and row["access"] == "body" and not row["notices"]


def analyze(proposals: list[Question], audit: dict, collection: Collection,
            documents: dict, search: dict) -> dict:
    if not proposals or len({p.id.casefold() for p in proposals}) != len(proposals):
        raise ValueError("expected distinct gap IDs")
    trace = audit["trace"]
    coverage = {
        "no_hits": [q["id"] for q in search["queries"] if not q["retrieved"] and not q["error"]],
        "failed": [q["id"] for q in search["queries"] if q["error"]],
        "truncated": [q["id"] for q in search["queries"] if q["total"] is not None
                      and q.get("page_status") not in {"continued", "exhausted"}
                      and q["total"] > q["retrieved"]],
        "pending": [c.work for c in collection.choices if c.decision == "pending"],
        "no_body": [work for work, d in documents.items() if d["access"] != "body"],
    }
    rows = {}
    for p in proposals:
        compared = [c.evidence for c in p.comparisons]
        check_references(p.basis, set(trace))
        check_references(compared, set(trace))
        if not all(anchored(trace[k]) for k in p.basis):
            raise ValueError(f"{p.id}: limitation requires checked body passages")
        covered = {k for k, r in trace.items() if r["relation"] == "support"
                   and claim_key(r["claim"]) == claim_key(p.contribution)}
        counter = set()
        for c in p.comparisons:
            row = trace[c.evidence]
            if c.relation != "unclear" and not anchored(row):
                raise ValueError("substantive comparisons must be anchored to the body")
            if c.relation == "covered":
                if row["relation"] != "support":
                    raise ValueError("coverage requires supporting evidence")
                covered.add(c.evidence)
            if c.relation == "counterexample":
                if row["relation"] not in {"support", "contradict"}:
                    raise ValueError("counterexample requires checked results")
                counter.add(c.evidence)
        for k, r in trace.items():
            if r["relation"] == "contradict" and claim_key(r["claim"]) == claim_key(p.contribution):
                counter.add(k)
        keys = sorted(set(p.basis + compared) | covered | counter)
        groups = {trace[k]["proposition"] for k in keys}
        conflicts = sorted(g for g in groups if audit["propositions"][g]["outcome"] == "conflict")
        unassessed = sorted(set(documents) - {trace[k]["work"] for k in compared})
        disposition = ("conflict" if conflicts or (covered and counter) else
                       "covered" if covered else "counterexample" if counter else "open_question")
        rows[p.id] = {
            **p.model_dump(), "disposition": disposition, "covered_by": sorted(covered),
            "counterexamples": sorted(counter), "conflicts": conflicts, "unassessed": unassessed,
            "locations": {k: trace[k]["locator"] for k in keys},
            "study_groups": sorted({trace[k]["study"] for k in keys}),
        }
    return {"coverage": coverage, "questions": rows}


def brief(row: dict, coverage: dict) -> str:
    items = [
        f'待核查的研究问题 {row["id"]}（{row["disposition"]}）。{row["question"]}',
        f'局限（{row["origin"]}，{", ".join(row["basis"])}）{row["limitation"]}',
        f'适用范围　{row["scope"]}', f'拟检验的主张　{row["contribution"]}',
        f'检验方法　{row["test"]}', f'证伪条件　{row["falsifier"]}',
    ]
    for c in row["comparisons"]:
        items.append(f'{c["evidence"]} · {c["relation"]} · {c["rationale"]}')
    for label, keys in [("可能已有覆盖", row["covered_by"]), ("反例", row["counterexamples"]),
                        ("冲突", row["conflicts"]), ("未逐项对照", row["unassessed"]), *coverage.items()]:
        if keys:
            items.append(f'{label} · {", ".join(keys)}')
    items += ["待查事项包括 " + "、".join(row["follow_up"]),
              "检索范围有限，不能据此宣称新颖。已有覆盖时仅考虑复现或边界检验，先处理反证和冲突。"]
    return "\n".join(items)


def report(result: dict) -> bytes:
    from ..workflow.report import plain

    lines = ["# 局限与最近工作对照", "", "[核查记录和原文定位](audit.json) · [查询](search.json) · "
             "[对照明细](gaps.json)", ""]
    for key, row in result["questions"].items():
        lines += [f'## {key} · {row["reviewer"]} ({row["reviewer_kind"]})', ""]
        lines += ["- " + plain(s) for s in brief(row, result["coverage"]).splitlines()]
        lines += [f'- {k} · {plain(v)}' for k, v in row["locations"].items()]
        lines.append("")
    return "\n".join(lines).encode()
