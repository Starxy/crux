"""Public metadata providers. Parse the saved response again for offline replay."""

import http.client
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from html import unescape
from typing import Annotated, Literal

from pydantic import Field, StringConstraints, field_validator, model_validator

from ..files import parse_json
from ..models import Record

PROVIDERS = ("crossref", "arxiv", "europepmc")
PMC = "https://www.ebi.ac.uk/europepmc/webservices/rest/"
ARXIV = "https://export.arxiv.org/api/query"
CROSSREF = "https://api.crossref.org/works"
DOI_PATTERN = r"10\.\d{4,9}/[^\s?#]+"
ARXIV_PATTERN = r"(?:[0-9]{4}\.[0-9]{4,5}|[a-z][a-z.-]*/[0-9]{7})(?:v[1-9][0-9]*)?"
_last: dict[str, float] = {}


def normalize(value: str) -> str:
    key = value.strip().lower()
    key = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", key)
    key = re.sub(r"^(?:https?://arxiv.org/abs/|arxiv:\s*)", "", key)
    return urllib.parse.unquote(key)


def identifier(value: str, pattern: str) -> str:
    key = normalize(value)
    if not re.fullmatch(pattern, key) or len(key) > 240 or ".." in key or "\\" in key:
        raise ValueError(f"invalid publication identifier: {value[:80]}")
    return key


def family(arxiv: str) -> str:
    return re.sub(r"v[0-9]+$", "", arxiv)


class Paper(Record):
    title: str
    authors: list[str] = []
    year: int | None = Field(default=None, ge=1000, le=9999)
    doi: str | None = None
    arxiv: str | None = None
    pmcid: str | None = Field(default=None, pattern=r"^PMC[1-9][0-9]{0,11}$")
    pmid: str | None = Field(default=None, pattern=r"^\d{1,12}$")
    abstract: str | None = None
    notices: list[str] = []
    related: list[str] = []

    @field_validator("doi")
    @classmethod
    def doi_key(cls, value):
        return identifier(value, DOI_PATTERN) if value else value

    @field_validator("arxiv")
    @classmethod
    def arxiv_key(cls, value):
        return identifier(value, ARXIV_PATTERN) if value else value

    @model_validator(mode="after")
    def identity(self):
        if not self.keys():
            raise ValueError("publication needs a stable identifier")
        return self

    def keys(self):
        arxiv_doi = self.doi.removeprefix("10.48550/arxiv.") if (self.doi or "").startswith("10.48550/arxiv.") else ""
        return [key for key in (self.doi, family(self.arxiv or arxiv_doi), self.pmcid,
                                "pmid:" + self.pmid if self.pmid else None) if key]

    def url(self) -> str:
        if self.arxiv:
            return "https://arxiv.org/abs/" + self.arxiv
        if self.doi:
            return "https://doi.org/" + self.doi
        return ("https://europepmc.org/articles/" + self.pmcid if self.pmcid else
                "https://pubmed.ncbi.nlm.nih.gov/" + self.pmid + "/")


class Query(Record):
    source: Literal["crossref", "arxiv", "europepmc", "catalog"]
    kind: Literal["query", "doi", "arxiv"]
    term: str = Field(max_length=360)
    limit: int = Field(ge=1, le=25)
    pages: int | None = Field(default=None, ge=2, le=12)
    page: int | None = Field(default=None, ge=1, le=12)
    cursor: str | None = Field(default=None, max_length=4096)

    @model_validator(mode="after")
    def valid(self):
        if self.pages is None:
            if self.page is not None or self.cursor is not None:
                raise ValueError("unexpected pagination")
        else:
            if self.kind != "query" or not self.page or self.page > self.pages:
                raise ValueError("only topical queries support multiple pages")
            if self.source in {"crossref", "europepmc"}:
                if not self.cursor or (self.page == 1 and self.cursor != "*"):
                    raise ValueError("missing or invalid initial cursor")
            elif self.cursor is not None:
                raise ValueError("unexpected cursor")
        if self.kind != "query":
            self.term = identifier(self.term, DOI_PATTERN if self.kind == "doi" else ARXIV_PATTERN)
        if ((self.kind == "arxiv" and self.source not in {"arxiv", "catalog"})
                or (self.source == "arxiv" and self.kind == "doi")):
            raise ValueError("unsupported identifier for provider")
        return self

    @property
    def offset(self):
        return ((self.page or 1) - 1) * self.limit

    def url(self) -> str:
        term = self.term
        if self.source == "catalog":
            return "local:catalog"
        if self.source == "crossref":
            if self.kind == "doi":
                return CROSSREF + "/" + urllib.parse.quote(term, safe="/")
            fields = {"query.bibliographic": term, "rows": self.limit}
            if self.cursor:
                fields["cursor"] = self.cursor
            return CROSSREF + "?" + urllib.parse.urlencode(fields)
        if self.source == "arxiv":
            param = ({"id_list": term} if self.kind == "arxiv" else
                     {"search_query": "all:" + term, "start": self.offset, "max_results": self.limit})
            return ARXIV + "?" + urllib.parse.urlencode(param)
        query = "DOI:" + term if self.kind == "doi" else term
        fields = {"query": query, "format": "json", "pageSize": self.limit}
        if self.cursor:
            fields["cursorMark"] = self.cursor
        return PMC + "search?" + urllib.parse.urlencode(fields, safe=":/")


class Result(Record):
    query: Query
    url: str
    raw: Annotated[str, StringConstraints(strip_whitespace=False)] | None = None
    error: str | None = None

    @model_validator(mode="after")
    def shape(self):
        if (self.raw is None) == (self.error is None) or self.url != self.query.url():
            raise ValueError("inconsistent query record")
        return self


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def fetch(url: str, cap: int = 2_097_152) -> str:
    host = urllib.parse.urlsplit(url).netloc
    if not url.startswith("https://") or host not in {
        "api.crossref.org", "export.arxiv.org", "www.ebi.ac.uk", "arxiv.org"
    }:
        raise ValueError("unapproved source")
    wait = 3.1 if host.endswith("arxiv.org") else 1.0
    delay = _last.get(host, 0) + wait - time.monotonic()
    if delay > 0:
        time.sleep(delay)
    _last[host] = time.monotonic()
    req = urllib.request.Request(url, headers={"User-Agent": "Crux-Research/0.1 (literature review)"})
    opener = urllib.request.build_opener(NoRedirect())
    try:
        with opener.open(req, timeout=25) as response:
            raw = response.read(cap + 1)
            if len(raw) > cap:
                raise ValueError("oversize")
            return raw.decode("utf-8-sig")
    except urllib.error.HTTPError as exc:
        raise ValueError(f"http_{exc.code}") from exc
    except UnicodeError as exc:
        raise ValueError("invalid_encoding") from exc
    except TimeoutError as exc:
        raise ValueError("timeout") from exc
    except (OSError, http.client.HTTPException) as exc:
        raise ValueError("network_error") from exc


def xml(raw: str):
    if re.search(r"<!ENTITY\b|<!DOCTYPE[^>]*\[", raw, re.I):
        raise ValueError("unsafe XML declaration")
    return ET.fromstring(raw)


def words(s):
    return " ".join(s.split())


def plain(s):
    return words(unescape(re.sub(r"<[^>]+>", " ", s or ""))) or None


def crossref(item):
    authors = [words(a.get("given", "") + " " + a.get("family", "")) or a.get("name")
               for a in item.get("author", [])]
    flags = [n.get("type", "update") for n in item.get("updated-by", [])]
    relations = item.get("relation", {})
    related = [r["id"] for key in ("is-preprint-of", "has-preprint", "is-version-of")
               for r in relations.get(key, []) if r.get("id")]
    dates = item.get("published", {}).get("date-parts") or [[None]]
    return Paper(title=item["title"][0], authors=[a for a in authors if a],
                 year=dates[0][0], doi=item["DOI"], abstract=plain(item.get("abstract")),
                 notices=flags, related=related)


def europe(item):
    names = [a.get("fullName") for a in item.get("authorList", {}).get("author", [])]
    if not names and item.get("authorString"):
        names = [a.strip() for a in item["authorString"].split(",")]
    return Paper(title=item["title"], authors=[name for name in names if name],
                 year=int(item["pubYear"]) if item.get("pubYear") else None,
                 doi=item.get("doi"), pmid=item.get("pmid"), pmcid=item.get("pmcid"),
                 abstract=plain(item.get("abstractText")),
                 notices=["retracted"] if item.get("isRetracted") in ("Y", True) else [])


def arxiv(entry):
    key = entry.findtext("{*}id").split("/abs/")[-1]
    year = entry.findtext("{*}published")
    return Paper(title=words(entry.findtext("{*}title")), arxiv=key, doi=entry.findtext("{*}doi"),
                 authors=[words(a.text) for a in entry.findall("{*}author/{*}name")],
                 year=int(year[:4]) if year else None, abstract=words(entry.findtext("{*}summary", "")) or None)


def parse_result(result: Result) -> tuple[list[Paper], int | None, str | None]:
    if result.error:
        return [], None, result.error
    q = result.query
    try:
        if q.source == "arxiv":
            doc = xml(result.raw)
            if doc.tag.split("}")[-1] != "feed":
                raise ValueError("not a feed")
            rows = doc.findall("{*}entry")
            total = int(doc.findtext("{*}totalResults", str(len(rows))))
            convert = arxiv
        else:
            obj = parse_json(result.raw)
            if q.source == "catalog":
                if not isinstance(obj, list):
                    raise ValueError("catalog must be an array")
                rows = [Paper.model_validate(p) for p in obj]
                if q.kind == "query":
                    terms = q.term.casefold().split()
                    rows = [p for p in rows if all(t in (p.title + " " + (p.abstract or "")).casefold()
                                                  for t in terms)]
                else:
                    rows = [p for p in rows if q.term in p.keys() or p.arxiv == q.term]
                total, convert = len(rows), Paper.model_validate
                rows = rows[q.offset:]
            elif q.source == "crossref":
                m = obj["message"]
                rows = m["items"] if q.kind == "query" else [m]
                total, convert = int(m.get("total-results", len(rows))), crossref
            else:
                rows = obj["resultList"]["result"]
                total, convert = int(obj["hitCount"]), europe
        if not isinstance(rows, list) or total < 0:
            raise ValueError("bad result set")
    except (KeyError, TypeError, AttributeError, ValueError, ET.ParseError, RecursionError):
        return [], None, "invalid_response"
    hits, invalid = [], 0
    for row in rows[:q.limit]:
        try:
            paper = convert(row)
            if q.kind != "query" and q.term not in paper.keys() and paper.arxiv != q.term:
                raise ValueError("wrong identifier")
            hits.append(paper)
        except (KeyError, ValueError, IndexError, TypeError, AttributeError):
            invalid += 1
    return hits, total, f"invalid_records:{invalid}" if invalid else None
