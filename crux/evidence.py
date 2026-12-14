"""Public abstract retrieval and exact passage provenance. No model-authored URLs."""
import asyncio
import hashlib
import html
import math
import re
import urllib.parse
import urllib.request
from collections import Counter

from .providers import NoRedirect, Reply, schema
from .review.contracts import parse, require, string

LEGACY_NOTE = " / Crux curator note, not a direct quotation: "
CITATION = schema(source=str, quote=str, claim=str,
                  relation=("support", "contradict", "context", "unclear"))


def terms(text):
    english = re.findall(r"[a-z0-9]{2,}", text.casefold())
    han = re.findall(r"[\u3400-\u9fff]+", text)
    return set(english + [part[i:i+2] for part in han for i in range(max(1, len(part)-1))])


def family(row):
    """A conservative title grouping for selection. Preserve every source in the ledger."""
    return " ".join(re.findall(r"\w+", row["title"].casefold())) or row["id"]


def select(sources, query, limit=5, width=1800):
    """One relevant window per source. A stored offset disambiguates repeated passages."""
    needles, candidates = terms(query), []
    for source in sources.values():
        text = source["text"]
        for start in range(0, len(text), width - 200):
            piece = text[start:start+width]
            candidates.append((source, start, piece, terms(piece + " " + source["title"]) & needles))
            if start + width >= len(text):
                break
    df = Counter(w for *_, keys in candidates for w in keys)
    ranked = sorted(candidates, key=lambda row: (
        -sum(math.log1p(len(candidates) / df[w]) for w in sorted(row[3])),
        -row[0].get("year", 0), row[0]["id"], row[1]))
    chosen = {}
    for source, start, piece, _ in ranked:
        # Multiple user-provided passages may deliberately share a title.
        key = family(source) if source["locator"] == "Crossref abstract" else source["id"]
        chosen.setdefault(key, {**source, "offset": start, "text": piece})
        if len(chosen) == limit:
            break
    return list(chosen.values())


def attribution(ref, source):
    """The first saved example used mixed passages. Never count its notes as quotations."""
    text, marker, _ = source["text"].partition(LEGACY_NOTE)
    if marker and ref["quote"] not in text:
        return "commentary"
    return source["access"]


def citations(records, passages, *, historical=False):
    seen = {row["id"]: row for row in passages}
    for item in records:
        doc = seen.get(item["source"])
        require(doc and string(item["quote"], "quote") in doc["text"],
                "citation not found in supplied passage")
        require(historical or attribution(item, doc) != "commentary", "curator notes are not evidence")
    return records


def clean(text):
    return " ".join(html.unescape(re.sub("<[^>]+>", " ", text)).split())


def crossref_records(payload):
    docs = {}
    for item in payload["message"]["items"]:
        abstract = clean(item.get("abstract") or "")
        doi = item.get("DOI")
        if not abstract or not item.get("title") or not isinstance(doi, str) or not doi.startswith("10."):
            continue
        aid = "CR" + hashlib.sha256(doi.casefold().encode()).hexdigest()[:15]
        authors = [" ".join(p.get(k, "") for k in ("given", "family")).strip()
                   for p in (item.get("author") or [])[:20]]
        year = (item.get("issued", {}).get("date-parts") or [[]])[0]
        docs[aid] = {"id": aid, "url": "https://doi.org/" + urllib.parse.quote(doi, safe="/"),
                     "text": abstract[:20000], "title": clean(item["title"][0]),
                     "locator": "Crossref abstract", "access": "abstract",
                     "authors": [a for a in authors if a], "year": year[0] if year and type(year[0]) is int else 0}
    return list(docs.values())


def _crossref(query, count, timeout):
    args = urllib.parse.urlencode({"query.bibliographic": query[:300], "rows": min(count*3, 30),
                                   "filter": "has-abstract:true",
                                   "select": "DOI,title,abstract,author,issued"})
    url = "https://api.crossref.org/works?" + args
    req = urllib.request.Request(url, headers={"User-Agent": "Crux/0.3 (local research workflow)"})
    try:
        with urllib.request.build_opener(NoRedirect).open(req, timeout=timeout) as resp:
            items = crossref_records(parse(resp.read(2 * 1024 * 1024)))[:count]
        return Reply({"documents": items, "status": "retrieved" if items else "empty"})
    except (OSError, ValueError, IndexError, KeyError, TypeError, AttributeError):
        return Reply({"documents": [], "status": "unavailable"})


async def search(query, count, timeout):
    return await asyncio.to_thread(_crossref, query, count, min(timeout, 25))
