"""Source-specific text extraction. Only data, never links from returned content."""

import re
import shutil
import subprocess
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path
from tempfile import TemporaryFile
from typing import Annotated, Literal

from pydantic import StringConstraints

from ..files import digest, read_json
from ..models import Record
from ..protocol import local_file
from .search import Choice, Work
from .sources import PMC, Paper, fetch, words, xml

MAX_TEXT = 8 * 1024 * 1024
MAX_LOCAL = 32 * 1024 * 1024


class Document(Record):
    kind: Literal["arxiv_html", "pmc_xml", "pdf_text", "text", "unavailable"]
    origin: str
    accessed_at: str
    raw: Annotated[str, StringConstraints(strip_whitespace=False)] | None = None
    file_sha256: str | None = None
    error: str | None = None


class Collection(Record):
    choices: list[Choice]
    documents: dict[str, Document]


def source_for(paper: Paper):
    if paper.arxiv:
        return "arxiv_html", "https://arxiv.org/html/" + paper.arxiv
    if paper.pmcid:
        return "pmc_xml", PMC + paper.pmcid + "/fullTextXML"
    return None, paper.url()


def extract_pdf(data: bytes):
    tool = shutil.which("pdftotext")
    if not tool or not data.startswith(b"%PDF-"):
        raise ValueError("PDF requires a local pdftotext executable and valid PDF")
    with TemporaryFile() as tmp:
        try:
            result = subprocess.run([tool, "-layout", "-enc", "UTF-8", "-eol", "unix", "-", "-"],
                                    input=data, stdout=tmp, stderr=subprocess.DEVNULL,
                                    timeout=45, check=False)
        except subprocess.TimeoutExpired as exc:
            raise ValueError("pdf_timeout") from exc
        if result.returncode or tmp.tell() > MAX_TEXT:
            raise ValueError("pdf_unreadable_or_too_large")
        tmp.seek(0)
        return tmp.read().decode("utf-8")


def acquire(choice: Choice, paper: Paper, root: Path | None, online: bool):
    stamp = datetime.now(UTC).date().isoformat()
    if choice.file:
        if root is None:
            raise ValueError("explicit --documents directory required for local files")
        path = local_file(root.resolve(), choice.file)
        ext = path.suffix.lower()
        if ext not in {".txt", ".md", ".pdf"} or path.stat().st_size > MAX_LOCAL:
            raise ValueError("expected a local .txt, .md or .pdf up to 32 MiB")
        data = path.read_bytes()
        body = extract_pdf(data) if ext == ".pdf" else data.decode("utf-8-sig")
        if not body.strip() or len(body.encode()) > MAX_TEXT:
            raise ValueError("empty or oversize local text")
        return Document(kind="pdf_text" if ext == ".pdf" else "text", origin=choice.file,
                        accessed_at=stamp, raw=body, file_sha256=digest(data))
    kind, origin = source_for(paper)
    if online and kind:
        try:
            return Document(kind=kind, origin=origin, accessed_at=stamp, raw=fetch(origin, MAX_TEXT))
        except ValueError as exc:
            error = str(exc)[:120]
    else:
        error = "offline" if not online else "no_supported_fulltext"
    return Document(kind="unavailable", origin=origin, accessed_at=stamp, error=error)


def selected(choices: list[Choice], works: list[Work]):
    items = {w.id: w for w in works}
    if len(choices) != len(items) or {c.work for c in choices} != set(items):
        raise ValueError("screen once per work, mark pending if unsure")
    out = {}
    for c in choices:
        paper = items[c.work].paper(c.hit)
        if c.decision != "pending" and not c.reason:
            raise ValueError("screening decision requires a reason")
        if c.decision == "include":
            out[c.work] = paper
        elif c.file:
            raise ValueError("only included papers may have files")
    if len(out) > 12:
        raise ValueError("select at most 12 papers per batch")
    return out


def collect(works: list[Work], screen: Path, root: Path | None, online: bool):
    rows = read_json(screen)
    if not isinstance(rows, list):
        raise ValueError("screen must be an array")
    choices = [Choice.model_validate(row) for row in rows]
    papers = selected(choices, works)
    docs = {}
    total = 0
    for c in choices:
        if c.work in papers:
            doc = acquire(c, papers[c.work], root, online)
            total += len((doc.raw or "").encode())
            if total > 24 * 1024 * 1024:
                raise ValueError("reduce collection size")
            docs[c.work] = doc
    return Collection(choices=choices, documents=docs)


class Article(HTMLParser):
    """Capture one block at a time, separating adjacent table cells."""
    def __init__(self):
        super().__init__()
        self.rows, self.parts = [], []
        self.block = self.skip = ""
        self.heading = "article"
        self.title = ""

    def handle_starttag(self, tag, attrs):
        if self.skip:
            return
        if tag in {"style", "script", "noscript", "svg", "annotation", "annotation-xml"}:
            self.skip = tag
        elif tag in {"title", "tr", "h1", "h2", "h3", "h4", "h5", "p", "figcaption", "caption"}:
            if not self.block:
                self.block = tag
        elif tag in {"td", "th", "br"} and self.block:
            self.parts.append(" ")

    def handle_data(self, data):
        if self.block and not self.skip:
            self.parts.append(data)

    def handle_endtag(self, tag):
        if self.skip:
            if self.skip == tag:
                self.skip = ""
        elif tag == self.block:
            text = words("".join(self.parts))
            if tag == "title":
                self.title = text
            elif tag.startswith("h"):
                self.heading = text[:160]
            elif text:
                self.rows.append((self.heading + " · " + tag, text))
            self.block, self.parts = "", []


def jats(raw: str, paper: Paper):
    root = xml(raw)
    ids = {e.text for e in root.findall(".//{*}article-id") if
           e.get("pub-id-type") in {"pmc", "pmcid", "pmcaid"}}
    if ids and paper.pmcid not in ids and paper.pmcid[3:] not in ids:
        raise ValueError("wrong_pmcid")
    body = root.find(".//{*}body")
    if body is None:
        raise ValueError("missing_article_body")
    title = root.find(".//{*}article-title")
    heading = "article"
    rows = []
    for tag in body.iter():
        name = tag.tag.split("}")[-1]
        if name == "title":
            heading = words("".join(tag.itertext()))[:160]
        elif name in ("p", "tr"):
            row = words(" ".join(tag.itertext()))
            if row:
                rows.append((heading + " · " + name, row))
    return "".join(title.itertext()) if title is not None else "", rows


def compact(s: str):
    return re.sub(r"[\W_]+", "", s.casefold())


def passages(doc: Document, paper: Paper, choice: Choice) -> dict:
    kind, origin = source_for(paper)
    if choice.file:
        if doc.origin != choice.file or doc.kind not in {"pdf_text", "text"} or not doc.file_sha256:
            raise ValueError("wrong local document")
    elif doc.origin != origin or doc.kind not in {kind, "unavailable"}:
        raise ValueError("wrong remote document")
    error, raw = doc.error, doc.raw or ""
    rows = []
    if doc.kind != "unavailable" and not error:
        try:
            if doc.kind == "arxiv_html":
                article = Article()
                article.feed(raw)
                article.close()
                title, rows = article.title, article.rows
            elif doc.kind == "pmc_xml":
                title, rows = jats(raw, paper)
            else:
                title = raw[:6000]
                for page, data in enumerate(raw.split("\f"), 1):
                    rows.extend((f"p.{page}", words(t)) for t in re.split(r"\n\s*\n", data) if words(t))
            title_key = compact(paper.title)
            if not title_key or title_key not in compact(title):
                error = "title_mismatch"
            elif not rows:
                error = "no_readable_body"
        except ValueError as exc:
            error = str(exc) if str(exc) in {"wrong_pmcid", "missing_article_body"} else "unreadable_body"
        except (SyntaxError, RecursionError, AssertionError):
            error = "unreadable_body"
    elif not error:
        raise ValueError("missing document access status")
    if error:
        rows = [("abstract", paper.abstract)] if paper.abstract else []
    items = {}
    for location, body in rows:
        for start in range(0, len(body), 3000):
            text = words(body[start:start+3000])
            if text:
                key = f"P{len(items)+1:04d}"
                items[key] = {"locator": location, "text": text}
    return {"source": paper.url(), "origin": doc.origin, "accessed_at": doc.accessed_at,
            "file_sha256": doc.file_sha256, "content_sha256": digest(raw.encode()) if raw else None,
            "access": "body" if not error else "abstract" if items else "metadata",
            "error": error, "passages": items}


def extract(works: list[Work], collection: Collection):
    papers = selected(collection.choices, works)
    if papers.keys() != collection.documents.keys():
        raise ValueError("missing or unexpected document")
    return {c.work: passages(collection.documents[c.work], papers[c.work], c)
            for c in collection.choices if c.work in papers}
