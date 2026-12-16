"""Freeze selected evidence at intake. Only researcher-supplied options initiate I/O."""
import hashlib
import html
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from ledger import decode, digest, require

TEXT = {".txt", ".md", ".rst", ".bib", ".tex", ".csv", ".tsv"}


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def local_matches(root, query):
    # Read named files or direct, visible text entries. Other formats are available to the host.
    folder = root.is_dir()
    paths = sorted(root.iterdir()) if folder else [root]
    found, skipped = [], 0
    for path in paths:
        if (path.name.startswith(".") or path.suffix.lower() not in TEXT or path.is_symlink()
                or not path.is_file() or (folder and path.resolve().parent != root)):
            skipped += 1
            continue
        try:
            raw = path.read_bytes()
            text = raw.decode("utf-8-sig")
        except (UnicodeDecodeError, OSError):
            skipped += 1
            continue
        if not text.strip():
            continue
        matches = [text.lower().find(term.lower()) for term in query.split()]
        hits = [i for i in matches if i >= 0]
        if query and not hits:
            continue
        start = max(0, min(hits, default=0) - 600)
        passage = text[start:start + 3000]
        sha = hashlib.sha256(raw).hexdigest()
        location = f"{path.name} · {start + 1}–{start + len(passage)}"
        item = dict(kind="file", locator=location, sha256=sha, origin="file:" + sha,
                    external=False, text=passage, offset=start, length=len(text))
        found.append((len(hits), item))
    return [item for _, item in sorted(found, key=lambda x: -x[0])], skipped


def register(study, records, query, provider, *, skipped=0, error=None, count=8):
    sources = study.setdefault("sources", {})
    catalog = study.setdefault("catalog", {})
    when = now()
    keys = []
    for item in records[:count]:
        meta = dict(item)
        passage = meta.pop("text")
        key = "S-" + digest((meta["origin"], passage))[:16]
        require(key not in sources or (key in catalog and sources[key] == passage), "source collision")
        keys.append(key)
        if key not in catalog:
            catalog[key] = dict(meta, accessed=when, excerpt_hash=digest(passage))
            if passage:
                sources[key] = passage
    study.setdefault("searches", []).append(dict(
        provider=provider, query=query, at=when, found=len(records), skipped=skipped, keys=keys,
        error=error, status="failed" if error else ("found" if records else "empty")))


def plain(text):
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", text)).split())


def crossref(query):
    """A record with no abstract is a lead. Do not place a title in the evidence corpus."""
    doi = re.fullmatch(r"(?:(?:doi:|https://doi.org/)\s*)?(10\.\d{4,9}/\S+)", query, re.I)
    base = "https://api.crossref.org/works"
    if doi:
        url = base + "/" + urllib.parse.quote(doi.group(1), safe="/")
    else:
        url = base + "?" + urllib.parse.urlencode({
            "query.bibliographic": query, "rows": 8, "select": "DOI,title,issued,abstract"})
    request = urllib.request.Request(url, headers={"User-Agent": "Crux/1.0 (research)",
                                                   "Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=20) as response:
        payload = decode(response.read(4_000_000))["message"]
    records = []
    for item in [payload] if doi else payload["items"]:
        identity = item["DOI"].lower()
        if doi:
            require(identity == doi.group(1).lower(), "unexpected DOI")
        abstract = plain(item.get("abstract") or "")
        title = plain((item.get("title") or [identity])[0])
        year = item.get("issued", {}).get("date-parts", [[None]])[0][0]
        records.append(dict(kind="abstract" if abstract else "metadata", origin="doi:" + identity,
                            locator="https://doi.org/" + identity, title=title, year=year,
                            external=bool(abstract), text=abstract, sha256=digest(item)))
    return records


def intake(study, project, libraries, query, public=()):
    require(not query or libraries, "local query needs a library")
    for name in libraries:
        root = (project / name).resolve(strict=True)
        records, skipped = local_matches(root, query)
        register(study, records, query, "local", skipped=skipped)
    for term in public:
        require(term.strip(), "empty public query")
        try:
            records = crossref(term.strip())
        except urllib.error.HTTPError as exc:
            register(study, [], term, "crossref", error=f"HTTP {exc.code}")
        except (OSError, ValueError, TypeError, IndexError, KeyError, AttributeError) as exc:
            register(study, [], term, "crossref", error=type(exc).__name__)
        else:
            register(study, records, term, "crossref")
    return study


def quote_match(lead, check):
    """Compare literal passages. A rendered formula may have lost its paired inline delimiters."""
    first, second = lead["quote"], check["quote"]
    if first == second:
        return "exact"
    if first and first in second:
        # Do not promote a substring of a different variable or number to a verified excerpt.
        left = r"(?<![A-Za-z0-9_])" if re.match(r"[A-Za-z0-9_]", first) else ""
        right = r"(?![A-Za-z0-9_])" if re.search(r"[A-Za-z0-9_]$", first) else ""
        if first[0].isdigit():
            left += r"(?<![-+−])(?<!\d[.,])"
        if first[-1].isdigit():
            right += r"(?![.,]\d)"
        if re.search(left + re.escape(first) + right, second):
            return "passage"
    if lead["kind"] in {"article", "abstract"}:
        def render(text):
            # Keep signs, variables, units, punctuation and every space inside the expression.
            return re.sub(r"\\\([ \t]*([^\\()\r\n]+?)[ \t]*\\\)", r"\1", text)
        if render(first) == render(second):
            return "inline_math"
    return None


def registered_passage(lead, check):
    # Preserve the longer reading, including negation and scope outside the original selection.
    return check["quote"] if quote_match(lead, check) == "passage" else lead["quote"]


def corroborates(lead, check):
    missing = {"?", "-", "unknown", "n/a", "na", "none", "null", "未知", "不明", "无", "待核", "未提供"}
    fields = ("locator", "origin", "version", "quote")
    return (check["status"] == "matched" and lead["kind"] != "metadata"
            and all(lead[field].strip().casefold() not in missing for field in fields)
            and check["location"].strip().casefold() not in missing
            and quote_match(lead, check) is not None)


def separate_lookups(receipts):
    from evidence import successful_tool
    contexts = [receipt.get("context") for receipt in receipts]
    kinds = ("web_search", "command_execution", "mcp_tool_call", "dynamic_tool_call", "retrieval")
    return (all(contexts) and contexts[0] != contexts[1]
            and all(successful_tool(receipt, kinds) for receipt in receipts))


def confirm_leads(tx, batch, job, checks):
    """Corroboration is an observation about two sessions, not a proof of entailment."""
    corroborated = separate_lookups([tx.completed_receipt(n) for n in (batch["job"], job)])
    batch.update(confirm=job, checks=checks, corroborated=corroborated)
    records = []
    for item in checks:
        lead = batch["leads"][item["id"]]
        if not corroborated or not corroborates(lead, item):
            continue
        text = registered_passage(lead, item)
        external = lead["kind"] in {"article", "abstract", "database"}
        records.append(dict(kind=lead["kind"], locator=lead["locator"], title=lead["title"],
                            version=lead["version"], origin=lead["origin"], location=item["location"],
                            sha256=digest(text), text=text, external=external,
                            verification="corroborated", quote_match=quote_match(lead, item),
                            jobs=[batch["job"], job]))
    return records


def attach_search(study, batch, records):
    from copy import deepcopy
    updated = deepcopy(study)
    query = " / ".join(f"{row['provider']} · {row['query']}" for row in batch["queries"])
    register(updated, records, query, "host", skipped=len(batch["leads"]) - len(records),
             count=len(records))
    if not records:
        updated["searches"][-1]["status"] = "unverified" if batch["leads"] else "empty"
    return updated
