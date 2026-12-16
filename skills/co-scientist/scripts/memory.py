"""Retrieve accountable study records from the ledger, including earlier versions."""
import re
from collections import Counter, defaultdict

from ledger import digest, encode, require


def quarantined(research):
    return bool(research.get("holds") or research.get("pending_clearance"))


def for_worker(state):
    """In the control, summaries are for the reader only, even after extension or explicit recall."""
    if state.get("history"):
        state = dict(state, history=[v for v in state["history"] if not quarantined(v["research"])])
    if state["config"].get("ablate") != "meta-review":
        return state
    history = [dict(v, research=dict(v["research"], overviews=[])) for v in state.get("history", [])]
    return dict(state, feedback=[], research=dict(state["research"], overviews=[]), history=history)


OVERVIEW_FIELDS = ("conclusion", "disagreements", "limitations", "next_test", "change_if")


def prior_overview(state):
    """Attach the original question and criterion. Old conclusions are hypotheses to re-examine."""
    for version in reversed(state.get("history", [])):
        research = version["research"]
        if research["overviews"]:
            row = research["overviews"][-1]
            study = research["study"]
            return dict(revision=version["revision"], job=row["job"], goal=study["goal"],
                        criterion=study["criterion"], result={k: row["result"][k] for k in OVERVIEW_FIELDS})
    return None


def entries(state):
    versions = [*state.get("history", [])]
    if "research" in state:
        versions.append(dict(revision=state["revision"], research=state["research"]))
    for version in versions:
        revision, r = version["revision"], version["research"]

        def row(kind, key, body, targets=(), important=False):
            return dict(id=f"R{revision}/{kind}/{key}", revision=revision, kind=kind,
                        targets=list(targets), important=important, body=body)

        yield row("scope", 1, dict(goal=r["study"]["goal"], criterion=r["study"]["criterion"],
                                   requirements=r.get("requirements", []),
                                   guidance=r["study"].get("scientist", [])))
        if r.get("plan"):
            yield row("plan", 1, r["plan"])
        for key, item in r["ideas"].items():
            yield row("idea", key, item, [key, *item["parents"]])
        for key, reviews in r["reviews"].items():
            for i, item in enumerate(reviews, 1):
                result = item["result"]
                negative = result["verdict"] != "admit" or result.get("severity") in {"major", "critical"}
                yield row("review", f"{key}/{i}", item, [key], negative)
        for key, item in r.get("investigations", {}).items():
            yield row("verification", key, item, [item["target"]], True)
        for match in r["matches"]:
            status = match.get("outcome", {}).get("status")
            if status:
                yield row("match", match["id"], match, match["pair"], status in {"disputed", "abstain"})
        for key, item in r.get("searches", {}).items():
            yield row("search", key, item)
        for key, text in r["study"].get("sources", {}).items():
            yield row("source", key, dict(text=text, meta=r["study"].get("catalog", {}).get(key)))
        for item in state["feedback"]:
            if item["revision"] == revision:
                yield row("feedback", item["version"], item)
        for item in r["overviews"]:
            yield row("overview", item["job"], item, important=True)
        for decision in r["decisions"]:
            yield row("decision", decision["job"], decision)
        for i, review in enumerate(r.get("scientists", []), 1):
            if review["revision"] == revision:
                yield row("scientist", i, review, [review["target"]], True)
        for i, action in enumerate(r.get("interventions", []), 1):
            if action["revision"] == revision:
                yield row("intervention", i, action, [action["target"]], True)
        for hold in r.get("holds", []):
            keys = [hold["target"]] if hold.get("target") else []
            yield row("hold", hold["job"], hold, keys, True)


def terms(text):
    words = re.findall(r"[a-z0-9_]+|[\u3400-\u9fff]+", text.casefold())
    return {token for word in words for token in
            ([word] if word.isascii() or len(word) < 3 else [word[i:i+2] for i in range(len(word)-1)])}


def cue(row):
    """One short pointer into an omitted record. Never present the cue as a conclusion."""
    body = row["body"]
    if row["kind"] == "verification":
        from evidence import premise_effect
        for i, item in enumerate(body["questions"]):
            status = body["checks"].get(str(i), {}).get("result", {}).get("status")
            if premise_effect(item, status) != "supported":
                return item["question"][:120]
    if row["kind"] == "match":
        for vote in body["votes"].values():
            if weakness := vote["result"].get("weakness"):
                return weakness[:120]
    text = body.get("result", body.get("proposal", body))
    for field in ("objection", "comment", "change_if", "review_check", "next_test", "reason",
                  "question", "limitations", "claim", "limits", "goal", "text", "method"):
        if isinstance(text.get(field), str):
            return text[field][:120]
    return ""


def recall(state, query="", targets=(), *, record=None, revision=None, kinds=None, budget=24000,
           included_reviews=None):
    """Small histories are lossless. Rank larger ones by topic, dissent, time and coverage."""
    require(budget >= 600, "recall budget must allow a readable excerpt")
    focus, keywords = set(targets), terms(query)
    rows = [row for row in entries(state)
            if (not revision or revision == row["revision"]) and (not kinds or row["kind"] in kinds)
            and (not record or record == row["id"])]
    if record:
        require(len(rows) == 1, "unknown study record")
    counts = Counter(row["kind"] for row in rows)
    groups = defaultdict(list)
    for row in rows:
        groups[(row["kind"], row["revision"])].append(row["id"])
    scored = []
    for i, row in enumerate(rows):
        series = groups[(row["kind"], row["revision"])]
        body = encode(row["body"])
        hits = len(terms(body) & keywords) if keywords else 0
        relevance = hits / max(len(keywords), 1)
        if query and query.casefold() in body.casefold():
            relevance += 2
        score = (4 * relevance + 3 * bool(focus.intersection(row["targets"]))
                 + 2 * row["important"] + (row["revision"] == state["revision"])
                 + (row["id"] in {series[0], series[-1]}))
        if included_reviews and row["kind"] == "review" and row["revision"] == state["revision"]:
            key = row["targets"][0]
            latest = state["research"]["reviews"][key][-1]
            if row["body"]["job"] == latest["job"] and included_reviews.get(key) == latest["result"]:
                # Keep the job, method and provenance. The result already has its own field.
                row = dict(row, body=dict(row["body"], result=dict(see="reviews", target=key)))
                body = encode(row["body"])
        scored.append((score, i, row, body))
    chosen, used, shortened = [], 0, 0
    pending = []
    for score, _, row, body in sorted(scored, reverse=True):
        original = row
        cost = len(encode(row))
        if not record and cost > min(budget, 6500):
            # Keep the trace identifier and an excerpt near the match, never silently truncate.
            span = max(100, min(budget - 380, 5800))
            start = max(0, body.casefold().find(query.casefold()) - span // 3) if query else 0
            row = dict(row, body=dict(excerpt=body[start:start+span], offset=start,
                                      length=len(body), sha256=digest(row["body"])))
            cost = len(encode(row))
        if not record and used + cost > budget:
            pending.append(original)
            continue
        if row is not original:
            pending.append(original)
            shortened += 1
        used += cost
        chosen.append(row)
    # The lookup index is a separate, bounded allowance. Preserve the original text budget.
    index, remaining = [], min(budget // 6, 3600)
    for row in pending:
        hint = dict(id=row["id"], cue=cue(row), important=row["important"])
        cost = len(encode(hint)) + 1
        if cost <= remaining:
            index.append(hint)
            remaining -= cost
    return dict(records=chosen, counts=dict(counts), total=len(rows), omitted=len(rows)-len(chosen),
                shortened=shortened, index=index, unindexed=len(pending)-len(index),
                query=query, current_revision=state["revision"])


def context(state, job, reviews=None):
    """No ratings, jury history or answers enter neutral checks or initial parallel proposals."""
    action, data = job["action"], job["data"]
    if action in ("overview", "feedback", "decide"):
        kinds = {"review", "match", "overview", "verification", "scientist", "scope",
                 "feedback", "search", "decision"}
    elif action == "evolve" or action == "generate" and "initial" not in data:
        kinds = {"review", "match", "overview", "verification", "scientist", "scope", "feedback"}
    elif action in ("full", "recheck", "decompose", "observation", "simulation"):
        kinds = {"review", "verification", "scientist", "scope", "feedback"}
    elif action == "plan" and state.get("history"):
        kinds = {"scope", "overview", "scientist", "feedback", "review"}
    else:
        return None
    query = data.get("focus") or data.get("route") or ""
    targets = data.get("parents", []) or ([data["target"]] if "target" in data else [])
    return recall(state, query, targets, kinds=kinds | {"intervention", "hold"}, included_reviews=reviews)
