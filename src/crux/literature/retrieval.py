"""Search a scientist-selected collection locally. No model-supplied paths or URLs."""

import math
import re
import unicodedata
from collections import Counter
from pathlib import Path

from pydantic import Field

from ..models import Identifier, Record
from .cli import read
from .documents import extract, selected
from .search import index


class Passage(Record):
    source: str
    locator: str
    document_sha256: str = Field(pattern="^[a-f0-9]{64}$")
    text: str


class Byline(Record):
    title: str
    authors: list[str]


class Library(Record):
    manifest_sha256: str = Field(pattern="^[a-f0-9]{64}$")
    passages: dict[Identifier, Passage]
    bylines: dict[Identifier, Byline]


def load_library(path: Path, expected: str | None = None) -> Library:
    packet, _, identity = read(path, expected)
    if not packet.collection:
        raise ValueError("library requires a screened literature collection")
    works, _ = index(packet.search)
    quarantined = {work.id for work in works if any(hit.paper.notices for hit in work.hits)}
    papers = selected(packet.collection.choices, works)
    passages, bylines = {}, {}
    for work, doc in extract(works, packet.collection).items():
        if doc["access"] != "body" or work in quarantined:
            continue
        paper = papers[work]
        bylines[work] = Byline(title=paper.title, authors=paper.authors)
        for pid, row in doc["passages"].items():
            if row.get("access", "body") == "body":
                passages[f"{work}-{pid}"] = Passage(
                    source=doc["source"], locator=row["locator"], text=row["text"],
                    document_sha256=doc["file_sha256"] or doc["content_sha256"],
                )
    if not passages:
        raise ValueError("no usable article body in this collection")
    return Library(manifest_sha256=identity, passages=passages, bylines=bylines)


def terms(text: str) -> set[str]:
    text = unicodedata.normalize("NFKC", text).casefold()
    return set(re.findall(r"[a-z][a-z0-9-]{2,}", text)) | set(re.findall(r"(?=([\u3400-\u9fff]{2}))", text))


def search(library: Library, queries: list[str], limit: int = 6) -> dict:
    """Rank by distinct matching terms, discounting ubiquitous terms and long passages."""
    wanted = terms(" ".join(queries))
    frequency, overlaps = Counter(), {}
    for key, passage in library.passages.items():
        tokens = terms(passage.text)
        shared = tokens & wanted
        if shared:
            frequency.update(shared)
            overlaps[key] = (sorted(shared), len(tokens))
    n = len(library.passages)
    scores = {
        k: math.fsum(1 + math.log((n + 1) / (1 + frequency[t])) for t in match) / math.sqrt(length)
        for k, (match, length) in overlaps.items()
    }
    keys = sorted(scores, key=lambda k: (-scores[k], k))[:limit]
    return {k: library.passages[k].model_dump() for k in keys}
