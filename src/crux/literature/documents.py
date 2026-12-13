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

from ..files import digest
from ..models import Record
from ..protocol import local_file
from .search import Choice, Work
from .sources import ARXIV_PATTERN, PMC, Paper, family, fetch, normalize, words, xml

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
    if not data.startswith(b"%PDF-"):
        raise ValueError("invalid_pdf")
    if not tool:
        raise ValueError("missing_pdftotext")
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


def acquire(choice: Choice, paper: Paper, root: Path | None, online: bool, rate_limited: set[str]):
    stamp = datetime.now(UTC).date().isoformat()
    if choice.file:
        if root is None:
            raise ValueError("explicit --documents directory required for local files")
        path = local_file(root.resolve(), choice.file)
        ext = path.suffix.lower()
        if ext not in {".txt", ".md", ".pdf"} or path.stat().st_size > MAX_LOCAL:
            raise ValueError("expected a local .txt, .md or .pdf up to 32 MiB")
        data = path.read_bytes()
        info = dict(origin=choice.file, accessed_at=stamp, file_sha256=digest(data))
        try:
            body = extract_pdf(data) if ext == ".pdf" else data.decode("utf-8-sig")
            if not body.strip() or len(body.encode()) > MAX_TEXT:
                raise ValueError("empty_or_oversize_text")
        except UnicodeError:
            return Document(kind="unavailable", error="invalid_encoding", **info)
        except OSError:
            return Document(kind="unavailable", error="extraction_error", **info)
        except ValueError as exc:
            return Document(kind="unavailable", error=str(exc), **info)
        return Document(kind="pdf_text" if ext == ".pdf" else "text", raw=body, **info)
    kind, origin = source_for(paper)
    if kind in rate_limited:
        error = "skipped_after_http_429"
    elif online and kind:
        try:
            return Document(kind=kind, origin=origin, accessed_at=stamp, raw=fetch(origin, MAX_TEXT))
        except ValueError as exc:
            error = str(exc)[:120]
            if error == "http_429":
                rate_limited.add(kind)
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


def collect(works: list[Work], rows: list[dict], root: Path | None, online: bool):
    choices = [Choice.model_validate(row) for row in rows]
    papers = selected(choices, works)
    docs = {}
    rate_limited = set()
    total = 0
    for c in choices:
        if c.work in papers:
            doc = acquire(c, papers[c.work], root, online, rate_limited)
            total += len((doc.raw or "").encode())
            if total > 24 * 1024 * 1024:
                raise ValueError("reduce collection size")
            docs[c.work] = doc
    return Collection(choices=choices, documents=docs)


class Article(HTMLParser):
    """Capture one block at a time, separating adjacent table cells."""
    containers = {"article", "section", "div", "aside", "nav", "footer", "header", "form", "dialog"}

    def __init__(self):
        super().__init__()
        self.rows, self.parts = [], []
        self.block = self.skip = ""
        self.heading = "article"
        self.title = ""
        self.identifiers = []
        self.frames, self.regions = [], []
        self.region = self.block_region = "outside"
        self.has_article = False

    def handle_starttag(self, tag, attrs):
        if self.skip:
            return
        if tag in self.containers:
            self.frames.append((tag, self.region))
            props = dict(attrs)
            classes = (props.get("class") or "").split()
            if tag == "article":
                self.has_article = True
                self.region = "body"
            elif (tag in {"aside", "nav", "footer", "header", "form", "dialog"}
                  or "hidden" in props or "ltx_bibliography" in classes):
                self.region = "metadata"
            elif ("ltx_abstract" in classes or "abstract" in classes
                  or (props.get("id") or "").lower().startswith("abstract")):
                self.region = "abstract"
        # Only the page's own identity hints, never ordinary citation links.
        if tag in {"a", "link", "meta"}:
            props = dict(attrs)
            if tag == "a" and props.get("title") == "Back to abstract page":
                self.identifiers.append((props.get("href") or "").removeprefix("/abs/"))
            elif tag == "link" and props.get("rel") == "canonical":
                link = props.get("href") or ""
                self.identifiers.append(link.replace("/html/", "/abs/"))
            elif tag == "meta" and props.get("name") == "citation_arxiv_id":
                self.identifiers.append(props.get("content") or "")
        if tag in {"style", "script", "noscript", "svg", "annotation", "annotation-xml"}:
            self.skip = tag
        elif tag in {"title", "tr", "h1", "h2", "h3", "h4", "h5", "p", "figcaption", "caption"}:
            if not self.block:
                self.block = tag
                self.block_region = "metadata" if "hidden" in dict(attrs) else self.region
        elif tag in {"td", "th", "br"} and self.block:
            self.parts.append(" ")

    def handle_data(self, data):
        if self.block and not self.skip:
            self.parts.append(data)

    def handle_endtag(self, tag):
        if self.skip:
            if self.skip == tag:
                self.skip = ""
        elif self.frames and self.frames[-1][0] == tag:
            _, self.region = self.frames.pop()
        elif tag == self.block:
            text = words("".join(self.parts))
            if tag == "title":
                self.title = text
            elif tag.startswith("h"):
                self.heading = text[:160]
            elif text:
                self.rows.append((self.heading + " · " + tag, text))
                region = self.block_region
                if self.heading.casefold() in {"abstract", "摘要"}:
                    region = "abstract"
                if self.heading.casefold() in {"references", "bibliography", "参考文献"}:
                    region = "metadata"
                self.regions.append(region)
            self.block, self.parts = "", []

    def levels(self):
        outside = "metadata" if self.has_article else "body"
        return [outside if r == "outside" else r for r in self.regions]


def jats(raw: str, paper: Paper):
    root = xml(raw)
    for entry in root.findall("./{*}front//{*}article-id"):
        kind, value = entry.get("pub-id-type"), (entry.text or "").strip()
        if not value:
            continue
        if kind in {"pmc", "pmcid", "pmcaid"} and value.upper().removeprefix("PMC") != paper.pmcid[3:]:
            raise ValueError("wrong_pmcid")
        if kind == "doi" and paper.doi and normalize(value) != paper.doi:
            raise ValueError("wrong_doi")
        if kind == "pmid" and paper.pmid and value != paper.pmid:
            raise ValueError("wrong_pmid")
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


def check_arxiv(paper: Paper, hints: list[str]):
    if paper.arxiv:
        for hint in hints:
            key = normalize(hint)
            if not re.fullmatch(ARXIV_PATTERN, key):
                continue
            if family(key) != family(paper.arxiv) or (
                key != family(key) and paper.arxiv != family(paper.arxiv) and key != paper.arxiv
            ):
                raise ValueError("wrong_arxiv")


def local_header(raw: str, paper: Paper) -> str:
    header = raw[:6000].split("\f", 1)[0]
    hints = re.findall(rf"^\s*arxiv:\s*({ARXIV_PATTERN})\b", header, re.I | re.M)
    check_arxiv(paper, hints)
    if paper.doi:
        # A labelled DOI in the document header, not a DOI in its references.
        doi = re.search(r"^\s*(?:doi:\s*|https?://doi\.org/)(10\.\d{4,9}/\S+)", header[:1000], re.I | re.M)
        if doi and normalize(doi[1]).rstrip(".,") != paper.doi.rstrip(".,"):
            raise ValueError("wrong_doi")
    return header


def passages(doc: Document, paper: Paper, choice: Choice) -> dict:
    kind, origin = source_for(paper)
    if choice.file:
        local_kind = "pdf_text" if Path(choice.file).suffix.lower() == ".pdf" else "text"
        if doc.origin != choice.file or doc.kind not in {local_kind, "unavailable"} or not doc.file_sha256:
            raise ValueError("wrong local document")
    elif doc.origin != origin or doc.kind not in {kind, "unavailable"}:
        raise ValueError("wrong remote document")
    error, raw = doc.error, doc.raw or ""
    rows, levels = [], []
    if doc.kind != "unavailable" and not error:
        try:
            if doc.kind == "arxiv_html":
                article = Article()
                article.feed(raw)
                article.close()
                check_arxiv(paper, article.identifiers)
                title, rows = article.title, article.rows
                levels = article.levels()
            elif doc.kind == "pmc_xml":
                title, rows = jats(raw, paper)
            else:
                title = local_header(raw, paper)
                for page, data in enumerate(raw.split("\f"), 1):
                    rows.extend((f"p.{page}", words(t)) for t in re.split(r"\n\s*\n", data) if words(t))
            title_key = compact(paper.title)
            if not title_key or title_key not in compact(title):
                error = "title_mismatch"
            elif levels and "body" not in levels:
                error = "no_readable_body"
            else:
                text = compact(" ".join(body for _, body in rows))
                if choice.file:
                    text = text.partition(title_key)[2]
                if text.removeprefix("abstract").removeprefix("摘要") in {"", compact(paper.abstract or "")}:
                    error = "no_readable_body"
        except ValueError as exc:
            known = {"wrong_pmcid", "wrong_pmid", "wrong_doi", "wrong_arxiv", "missing_article_body"}
            error = str(exc) if str(exc) in known else "unreadable_body"
        except (SyntaxError, RecursionError, AssertionError):
            error = "unreadable_body"
    elif not error:
        raise ValueError("missing document access status")
    if error:
        rows = [("abstract", paper.abstract)] if paper.abstract else []
        levels = []
    items = {}
    for number, (location, body) in enumerate(rows):
        for start in range(0, len(body), 3000):
            text = words(body[start:start+3000])
            if text:
                key = f"P{len(items)+1:04d}"
                items[key] = {"locator": location, "text": text}
                if levels and levels[number] != "body":
                    items[key]["access"] = levels[number]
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
