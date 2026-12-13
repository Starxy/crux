"""Bounded searches, with one preserved response per provider and query."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import Field

from ..files import digest, encode, parse_json, read_text
from ..models import Identifier, Record
from .sources import PROVIDERS, Paper, Query, Result, fetch, normalize, parse_result


class Search(Record):
    timestamp: str
    results: list[Result] = Field(min_length=1, max_length=12)
    expected: list[str] = []


class Choice(Record):
    work: Identifier
    hit: Identifier
    decision: Literal["include", "exclude", "pending"] = "pending"
    reason: str | None = None
    file: str | None = None
    study: Identifier | None = None


class Hit(Record):
    id: str
    query: str
    paper: Paper


class Work(Record):
    id: str
    hits: list[Hit] = []
    related: list[str] = []

    def paper(self, key: str) -> Paper:
        for h in self.hits:
            if h.id == key:
                return h.paper
        raise ValueError(f"hit does not belong to {self.id}: {key}")

    def keys(self):
        return {key.casefold() for h in self.hits for key in h.paper.keys()}


@dataclass
class Pages:
    cursors: set[str] = field(default_factory=set)
    seen: set[tuple] = field(default_factory=set)


def advance(result: Result, hits: list[Paper], total: int | None, error: str | None,
            history: Pages) -> tuple[Query | None, str, str | None]:
    """Compute the next request solely from this response and the original limits."""
    q = result.query
    if error or total is None:
        return None, "error", error
    ids = {(p.arxiv, p.doi, p.pmcid, p.pmid) for p in hits}
    if ids and ids <= history.seen:
        return None, "error", "repeated_page"
    history.seen.update(ids)
    if q.offset + len(hits) >= total:
        return None, "exhausted", None
    if len(hits) < q.limit:
        return None, "error", "incomplete_page"
    if q.page == q.pages:
        return None, "page_limit", None
    cursor = None
    if q.cursor is not None:
        history.cursors.add(q.cursor)
        data = parse_json(result.raw)
        cursor = (data["message"].get("next-cursor") if q.source == "crossref"
                  else data.get("nextCursorMark"))
        if not isinstance(cursor, str) or not cursor or len(cursor) > 4096 or any(c.isspace() for c in cursor):
            return None, "error", "invalid_cursor"
        if cursor in history.cursors:
            return None, "error", "repeated_cursor"
    return Query(**dict(q.model_dump(), page=q.page + 1, cursor=cursor)), "continued", None


def run(queries: list[str], dois: list[str], arxiv: list[str], providers: list[str],
        limit: int, catalog: Path | None, expected: list[str], pages: int = 1) -> Search:
    if catalog and providers:
        raise ValueError("catalog mode cannot select online providers")
    if not 1 <= pages <= 12 or (not queries and pages > 1):
        raise ValueError("use 1 to 12 pages with --query")
    known = list(dict.fromkeys(normalize(e) for e in expected))
    if any(not e for e in known):
        raise ValueError("expected publication identifiers cannot be empty")
    jobs = []
    modes = (("query", queries, PROVIDERS), ("doi", dois, ("crossref", "europepmc")),
             ("arxiv", arxiv, ("arxiv",)))
    for kind, terms, supported in modes:
        sources = ["catalog"] if catalog else [s for s in supported if not providers or s in providers]
        if terms and not sources:
            raise ValueError(f"no selected provider supports {kind}")
        for term in dict.fromkeys(terms):
            for provider in sources:
                paging = {}
                if pages > 1 and kind == "query":
                    paging = {"pages": pages, "page": 1}
                    if provider in {"crossref", "europepmc"}:
                        paging["cursor"] = "*"
                job = Query(kind=kind, source=provider, term=term, limit=limit, **paging)
                if job not in jobs:
                    jobs.append(job)
    if not 1 <= sum(q.pages or 1 for q in jobs) <= 12:
        raise ValueError("request 1 to 12 provider queries including all requested pages")
    raw = read_text(catalog) if catalog else None
    timestamp = datetime.now(UTC).isoformat()
    results = []
    rate_limited = set()
    for q in jobs:
        history = Pages()
        while q:
            url = q.url()
            if q.source in rate_limited:
                results.append(Result(query=q, url=url, error="skipped_after_http_429"))
                break
            try:
                result = Result(query=q, url=url, raw=raw if catalog else fetch(url))
            except ValueError as exc:
                result = Result(query=q, url=url, error=str(exc)[:120])
                if result.error == "http_429":
                    rate_limited.add(q.source)
            results.append(result)
            if not q.pages:
                break
            q, _, _ = advance(result, *parse_result(result), history)
    return Search(timestamp=timestamp, results=results, expected=known)


def group(hits: list[Hit]) -> list[Work]:
    # Connected components of exact identifiers only. Keep versions and every channel.
    parent = list(range(len(hits)))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    seen = {}
    for i, hit in enumerate(hits):
        for key in hit.paper.keys():
            other = seen.setdefault(key, i)
            parent[root(i)] = root(other)
    groups = {}
    for i, hit in enumerate(hits):
        groups.setdefault(root(i), []).append(hit)
    works = [Work(id=f"S{n:03d}", hits=rows) for n, rows in enumerate(groups.values(), 1)]
    for i, a in enumerate(works):
        for b in works[:i]:
            titles = {h.paper.title.casefold() for h in a.hits}
            refs_a = {normalize(x) for h in a.hits for x in h.paper.related}
            refs_b = {normalize(x) for h in b.hits for x in h.paper.related}
            if (titles.intersection(h.paper.title.casefold() for h in b.hits)
                    or refs_a & b.keys() or refs_b & a.keys()):
                a.related.append(b.id)
                b.related.append(a.id)
    return works


def index(search: Search) -> tuple[list[Work], dict]:
    hits, log = [], []
    pending, history = None, Pages()
    for i, result in enumerate(search.results, 1):
        q = result.query
        if (pending is not None and q != pending) or (pending is None and (q.page or 1) != 1):
            raise ValueError("page does not follow the recorded provider response")
        papers, total, error = parse_result(result)
        info = q.model_dump(exclude_none=True)
        if q.pages:
            if q.page == 1:
                history = Pages()
            pending, info["page_status"], error = advance(result, papers, total, error, history)
        key = f"Q{i:03d}"
        log.append({"id": key, **info, "url": result.url,
                    "total": total, "retrieved": len(papers), "error": error,
                    "response_sha256": digest(result.raw.encode()) if result.raw else None})
        for paper in papers:
            hits.append(Hit(id=f"R{len(hits)+1:03d}", query=key, paper=paper))
    if pending is not None:
        raise ValueError("missing continuation of a paged query")
    works = group(hits)
    errors = sum(bool(row["error"]) for row in log)
    status = ("failed" if errors == len(log) and not hits else "partial" if errors
              else "ok" if hits else "empty")
    keys = {s for w in works for s in w.keys()} | {h.paper.arxiv for h in hits if h.paper.arxiv}
    found = [e for e in search.expected if e in keys]
    return works, {"timestamp": search.timestamp, "status": status, "queries": log,
                   "hits": len(hits), "works": len(works), "known": search.expected, "found": found,
                   "known_recall": len(found) / len(search.expected) if search.expected else None}


def output(search: Search, works: list[Work], report: dict) -> dict[str, bytes]:
    choices = [Choice(work=w.id, hit=w.hits[0].id).model_dump() for w in works]
    return {"search.json": encode(report), "works.json": encode([w.model_dump() for w in works]),
            "screen-template.json": encode(choices)}
