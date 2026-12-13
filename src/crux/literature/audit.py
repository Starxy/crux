"""Passage presence, human attestation and study independence are separate facts."""

from collections import defaultdict
from datetime import UTC, date, datetime
from typing import Literal

from pydantic import Field, field_validator

from ..files import encode
from ..models import Evidence, Identifier, Record
from .documents import Collection
from .search import Work
from .sources import words


class Anchor(Record):
    passage: Identifier
    excerpt: str = Field(max_length=500)


def claim_key(text: str) -> str:
    return words(text.casefold()).rstrip("。.")


class Check(Record):
    id: Identifier
    proposition: Identifier
    claim: str = Field(max_length=2000)
    work: Identifier
    anchors: list[Anchor] = Field(default_factory=list, max_length=10)
    relation: Literal["support", "contradict", "context", "unknown"]
    scope: str
    rationale: str
    reviewer: Identifier
    reviewer_kind: Literal["agent", "human"]
    checked_at: str
    source_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")

    @field_validator("checked_at")
    @classmethod
    def iso_date(cls, value):
        if date.fromisoformat(value).isoformat() != value:
            raise ValueError("use YYYY-MM-DD")
        if value > datetime.now(UTC).date().isoformat():
            raise ValueError("claim check cannot be in the future (UTC)")
        return value


def evaluate(checks: list[Check], collection: Collection, works: list[Work], docs: dict, search: dict):
    if not checks or len({c.id.lower() for c in checks}) != len(checks):
        raise ValueError("need unique evidence IDs")
    included = {c.work: c for c in collection.choices if c.decision == "include"}
    by_id = {w.id: w for w in works}
    queries = {q["id"]: q for q in search["queries"]}
    records, trace, statements, labels = [], {}, {}, {}
    groups = defaultdict(list)
    for c in checks:
        if c.work not in included:
            raise ValueError(f"{c.id}: work must have been included")
        key = claim_key(c.claim)
        if not key or labels.setdefault(key, c.proposition) != c.proposition:
            raise ValueError("use one proposition ID for the same claim, including counterevidence")
        if statements.setdefault(c.proposition.lower(), (c.proposition, c.claim)) != (c.proposition, c.claim):
            raise ValueError("use the same proposition ID and claim text across checks")
        choice, doc, work = included[c.work], docs[c.work], by_id[c.work]
        paper = work.paper(choice.hit)
        if c.source_sha256 and c.source_sha256 != (doc["file_sha256"] or doc["content_sha256"]):
            raise ValueError("claim check was for another document")
        if c.checked_at < doc["accessed_at"] and not c.source_sha256:
            raise ValueError("older checks require the original document digest")
        locations, access = [], doc["access"]
        for anchor in c.anchors:
            block = doc["passages"].get(anchor.passage)
            if not block or words(anchor.excerpt) not in block["text"]:
                raise ValueError(f"{c.id}: excerpt absent at {anchor.passage}")
            if block.get("access") == "metadata":
                raise ValueError(f"{c.id}: navigation and reference listings are not article passages")
            if block.get("access") == "abstract":
                access = "abstract"
            locations.append(f'{anchor.passage} ({block["locator"]})')
        anchored = bool(locations) and access == "body"
        notices = sorted({n for hit in work.hits for n in hit.paper.notices})
        if c.relation in {"support", "contradict"} and (not anchored or notices):
            raise ValueError(f"{c.id}: inspect the body and resolve publication notices first")
        attested = (anchored and c.reviewer_kind == "human" and c.relation in {"support", "contradict"}
                    and not notices)
        online_hit = any(queries[h.query]["source"] != "catalog" for h in work.hits)
        status = ("claim_verified" if attested else "fulltext_checked" if anchored else
                  "metadata_verified" if online_hit else "unknown")
        where = ", ".join(locations) or "no passage checked"
        record = Evidence(id=c.id, source_id=doc["source"], locator=f"{work.id} · {where}",
                          claim=c.claim, polarity=c.relation, accessed_at=doc["accessed_at"],
                          verification_status=status)
        records.append(record.model_dump())
        trace[c.id] = {
            **c.model_dump(), "source": doc["source"], "hit": choice.hit, "title": paper.title,
            "origin": doc["origin"], "screen_reason": choice.reason, "study": choice.study or work.id,
            "related": work.related, "notices": notices, "content_sha256": doc["content_sha256"],
            "file_sha256": doc["file_sha256"], "access": access, "access_error": doc["error"],
            "locator": record.locator, "verification_status": status,
            "queries": [queries[key] for key in dict.fromkeys(hit.query for hit in work.hits)],
        }
        groups[c.proposition].append(trace[c.id])

    decisions = {}
    for key, rows in groups.items():
        sides = {r["relation"] for r in rows}
        signed = {r["relation"] for r in rows if r["verification_status"] == "claim_verified"}
        outcome = ("conflict" if {"support", "contradict"} <= sides else
                   "supported" if "support" in signed else "contradicted" if "contradict" in signed
                   else "unresolved")
        decisions[key] = {"claim": rows[0]["claim"], "outcome": outcome,
                          "evidence_ids": [r["id"] for r in rows],
                          "study_groups": sorted(set(r["study"] for r in rows))}
    if len(encode(records)) > 1_048_576:
        raise ValueError("evidence export exceeds 1 MiB")
    metrics = {
        "claims": len(decisions), "evidence": len(records),
        "conflicts": sum(d["outcome"] == "conflict" for d in decisions.values()),
        "unresolved": sum(d["outcome"] == "unresolved" for d in decisions.values()),
        "support_rate": sum(d["outcome"] == "supported" for d in decisions.values()) / len(decisions),
        "source_access_rate": sum(d["access"] == "body" for d in docs.values()) / len(included),
        "known_recall": search["known_recall"],
    }
    return records, {"metrics": metrics, "propositions": decisions, "trace": trace}


def report(audit: dict) -> bytes:
    from ..workflow.report import plain

    lines = ["# 文献核查报告", "", "片段命中仅确认文本位置。核查人类型为提交者声明，程序不验证身份。",
             "来源可查率按纳入记录中可读取正文的比例计算。主张支持率只计人工确认且无冲突的主张。",
             "", "[来源与查询](search.json) · [筛选](screen.json) · [原文片段](documents.json) · "
             "[核查记录](audit.json) · [摘记](evidence.json)", ""]
    for key, group in audit["propositions"].items():
        lines += [f'## {key} · {group["outcome"]}', "", plain(group["claim"]), ""]
        for eid in group["evidence_ids"]:
            r = audit["trace"][eid]
            qs = ", ".join(q["id"] for q in r["queries"])
            lines += [
                f'- {eid} · {r["study"]} · {r["relation"]} · {r["verification_status"]} '
                f'· {r["reviewer"]} ({r["reviewer_kind"]})',
                f'  - {plain(r["source"])} · {plain(r["locator"])} · {qs}',
                f'  - {plain(r["rationale"])} 适用范围为 {plain(r["scope"])}',
            ]
        lines.append("")
    return "\n".join(lines).encode()
