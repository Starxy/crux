"""Turn reviewed alternatives into match requests, never into synthetic ballots."""
import hashlib
import re

from evidence import blocked_by
from ledger import digest, encode, require
from protocol import ROOT

# Only these two reviewed, pure calculators are used from the optional installed modules.
CALCULATORS = {
    "proximity": ("proximity", "graph",
                  "e1ed0c29eaa2e6a4572b4e4eaea9c8285b1562287cd260f8d13280d31ec8e26b"),
    "ranking": ("elo", "replay",
                "4cf0477144cbd99fcad2c1a9645519471833bc4c9eaeca7efd45a18f10478242"),
}


def calculator(role, root=ROOT):
    filename, function, expected = CALCULATORS[role]
    path = root / ("co-scientist-" + role) / "scripts" / (filename + ".py")
    source = path.read_bytes().replace(b"\r\n", b"\n")
    require(hashlib.sha256(source).hexdigest() == expected, f"incompatible calculator: {role}")
    namespace = {"__name__": filename}
    # Execute exactly the bytes checked above, without importing from the working directory.
    exec(compile(source, str(path), "exec"), namespace)
    return namespace[function]


def edge_map(r):
    return {tuple(e["pair"]): e for e in r["edges"]}


def admitted(r):
    """Only a reviewed, distinct version with all of its earlier edges can enter."""
    ids = sorted(r["ideas"])
    edges = edge_map(r)
    eligible, aliases, pending = [], {}, set()
    for i, key in enumerate(ids):
        if key in r.get("withdrawn", {}):
            continue
        rows = r["reviews"].get(key)
        if not rows or any((other, key) not in edges for other in ids[:i]):
            pending.add(key)
            continue
        if blocked_by(r, key):
            continue
        # An earlier duplicate could otherwise displace this entrant during a vote.
        if any(edges[other, key]["relation"] == "duplicate" for other in pending):
            pending.add(key)
            continue
        same = next((other for other in eligible
                     if edges[other, key]["relation"] == "duplicate"), None)
        if same:
            aliases[key] = same
        else:
            eligible.append(key)
    return eligible, aliases


def revision_targets(r):
    """A repairable version may need work even though it cannot compete yet."""
    aliases = admitted(r)[1]
    return sorted(key for key, rows in r["reviews"].items()
                  if key not in r.get("withdrawn", {}) and key not in aliases
                  and rows[-1]["result"]["verdict"] != "reject")


def pool(r):
    return dict(goal=r["study"]["goal"], reviews=r["edges"],
                candidates={key: {k: item["proposal"][k] for k in ("mechanism", "prediction", "test")}
                            for key, item in r["ideas"].items()})


def book(r):
    """A withdrawal removes the version from current standings, not from history."""
    ids, _ = admitted(r)
    active = set(ids)
    matches = [m["record"] for m in r["matches"] if "record" in m and set(m["pair"]) <= active
               and m.get("outcome", {}).get("status") != "excluded"]
    return dict(question=r["study"]["goal"], criterion=r["study"]["criterion"],
                candidates={k: r["ideas"][k]["proposal"]["title"] for k in ids}, matches=matches)


def rankings(r, replay):
    current = book(r)
    if current["candidates"]:
        return replay(current)
    return dict(groups=[], unrated=[], coverage=dict(scored_pairs=0, possible_pairs=0), matches=[])


def contenders(table):
    return [row["id"] for group in table["groups"]
            for row in group if row["elo"] == group[0]["elo"]]


def latest_games(r):
    return {tuple(m["pair"]): m for m in r["matches"]}


def paused_comparisons(r):
    """A new exploration may try two inconclusive pairings before consulting again."""
    games = r["matches"]
    if len(games) - r.get("comparison_start", 0) < 2:
        return []
    last = games[-2:]
    if all(m.get("outcome", {}).get("status") in {"abstain", "disputed", "draw"} for m in last):
        return [m["id"] for m in last]
    return []


def passage_key(ref):
    # Do not reward copying an earlier quote under a new source key or changing its punctuation.
    return " ".join(ref["quote"].split()).strip("。，,;；.!！？? ")


def new_basis(r, previous, through=None):
    """Verify the change against both frozen exhibits, not a digest of a reviewer's prose."""
    if previous.get("outcome", {}).get("status") not in ("disputed", "abstain"):
        return []
    counts = previous["basis"].get("review_counts")
    if not counts:
        return []
    seen = set()
    for key in previous["pair"]:
        shown = [r["ideas"][key]["proposal"]]
        shown.extend(row["result"] for row in r["reviews"][key][:counts[key]])
        seen.update(passage_key(ref) for item in shown for ref in item.get("evidence", []))
    reasons = []
    for key in previous["pair"]:
        stop = through[key] if through else None
        for row in r["reviews"][key][counts[key]:stop]:
            result = row["result"]
            if result["verdict"] != "admit" or result.get("disposition", "resolved") != "resolved":
                continue
            for ref in result.get("evidence", []):
                text = passage_key(ref)
                if not text or any(text in old for old in seen):
                    continue
                seen.add(text)
                reasons.append(dict(target=key, job=row["job"], source=ref["source"],
                                    quote_hash=digest(ref["quote"])))
    return reasons


def select_pair(r, graph, table):
    """Choose an uncovered reviewed pair. Raw lexical similarity only breaks ties."""
    ids, _ = admitted(r)
    played = latest_games(r)
    groups = {row["id"]: i for i, group in enumerate(table["groups"]) for row in group}
    scores = {row["id"]: row["elo"] for group in table["groups"] for row in group}
    leaders = set(contenders(table))
    options = []
    for edge in graph["edges"]:
        a, b = edge["pair"]
        relation = edge["review"]
        previous = played.get((a, b))
        if (a not in ids or b not in ids or not relation
                or relation["relation"] in {"duplicate", "unrelated"}):
            continue
        if previous and not (additional := new_basis(r, previous)):
            continue
        new = int(a not in groups) + int(b not in groups)
        bridge = a in groups and b in groups and groups[a] != groups[b]
        close = relation["score"]
        contrast = relation["relation"] == "contrast"
        leading = len(leaders.intersection((a, b)))
        gap = abs(scores[a] - scores[b]) if not new and not bridge else None
        direct = a in r["ideas"][b].get("parents", []) or b in r["ideas"][a].get("parents", [])
        key = (new, bridge, contrast, close, direct, leading, -(gap or 0), edge["lexical"] or 0)
        basis = dict(unrated=new, bridge=bridge, direct=direct, relation=relation, leaders=leading,
                     rating_gap=gap, lexical=edge["lexical"])
        if previous:
            basis["reassessment_of"] = previous["id"]
            basis["new_evidence"] = additional
        options.append((key, edge["pair"], basis))
    if options:
        _, pair, basis = max(options, key=lambda x: x[0])
        return dict(pair=pair, basis=basis,
                    debate=not played or "reassessment_of" in basis or basis["leaders"] == 2 or basis["bridge"]
                    or (basis["relation"]["score"] >= 4 and basis["relation"]["relation"] == "contrast"))
    return None


def anonymous(value, names=()):
    if isinstance(value, list):
        return [anonymous(v, names) for v in value]
    if isinstance(value, dict):
        # Never rewrite verbatim evidence, source identifiers or requested forecast IDs.
        return {k: v if k in {"source", "quote", "case_id", "value"} else anonymous(v, names)
                for k, v in value.items()}
    if isinstance(value, str):
        for name in names:
            if len(name.strip()) > 1:
                value = re.sub(re.escape(name.strip()), "评审者", value, flags=re.IGNORECASE)
        return re.sub(r"(?<![a-zA-Z0-9])H[0-9]{6}(?![0-9])|"
                      r"候选(?:方案|假设)?\s*#?\s*[0-9]+(?![0-9.])|"
                      r"(?:(?:研究者|科学家|用户)(?:提交的)?)?原案", "该版本", value)
    return value


def ballot(r, match, reverse):
    """Swap the *whole* exhibit. Do not expose the route, provenance, scores or other vote."""
    exhibits = []
    for pos, key in zip("AB", match["pair"]):
        proposal = r["ideas"][key]["proposal"]
        # Archived v1 exhibits retained the initial verdict. Current packets expose the arguments only.
        omit = {"uptake", "contribution", "resolutions"}
        if "requirements" in r:
            omit.update({"verdict", "safety", "issue", "severity", "disposition", "novelty"})
        rows = r["reviews"][key]
        counts = match["basis"].get("review_counts")
        if counts:
            rows = rows[:counts[key]]

        def arguments(row):
            return {k: v for k, v in row["result"].items() if k not in omit}

        data = dict(proposal={k: v for k, v in proposal.items()
                              if k not in {"title", "change", "work", "uptake", "safety"}},
                    review=arguments(rows[-1]))
        if counts and len(rows) > 1:
            data["earlier_checks"] = [dict(method=row["method"], findings=arguments(row))
                                      for row in rows[:-1]]
        for step in ("opening", "reply"):
            if step in match:
                data[step] = match[step][pos]
        exhibits.append(anonymous(data, [item["reviewer"] for item in r.get("scientists", [])]))
    return dict(zip("AB", reversed(exhibits) if reverse else exhibits))


def challenges(r, key, budget=16000):
    """Revisit the original dispute without giving the reviewer the jury's preferences."""
    names = [item["reviewer"] for item in r.get("scientists", [])]
    unresolved = {"disputed", "abstain"}
    matches = [m for m in reversed(r["matches"]) if key in m["pair"] and "record" in m
               and m["outcome"]["status"] != "excluded"]
    matches.sort(key=lambda m: m["outcome"]["status"] not in unresolved)
    items, omitted = [], []
    for match in matches:
        exhibits = ballot(r, match, match["pair"][1] == key)
        arguments = {}
        for name, entry in zip(("candidate", "opponent"), exhibits.values()):
            proposal = entry["proposal"]
            checks = [v["findings"] for v in entry.get("earlier_checks", [])] + [entry["review"]]
            arguments[name] = dict(claim=proposal["claim"], prediction=proposal["prediction"],
                                   evidence=[v for row in [proposal, *checks] for v in row["evidence"]],
                                   opening=entry.get("opening"), reply=entry.get("reply"))
        comments = [{f: item["result"][f] for f in ("weakness", "change_if", "reason")}
                    for item in match["votes"].values()]
        case = dict(match=match["id"], unresolved=match["outcome"]["status"] in unresolved,
                    objections=anonymous(comments, names), **arguments)
        size = len(encode(case))
        if items and size > budget:
            omitted.append(match["id"])
        else:
            items.append(case)
            budget -= size
    return dict(matches=items, omitted=omitted)


def arrange(tx, pair):
    matches = tx.s["research"]["matches"]
    mid = len(matches) + 1
    require(not matches or "record" in matches[-1], "another match is open")
    match = dict(pair, id=f"M{mid:04d}", votes={})
    research = tx.s["research"]
    match["basis"] = dict(match["basis"],
                          review_counts={key: len(research["reviews"][key]) for key in pair["pair"]})
    matches.append(match)
    tx.event("pair_selected", revision=tx.s["revision"], **match)
    if match["debate"]:
        tx.enqueue("ranking", "opening", f"opening/{mid}", match=mid)
    else:
        ask_votes(tx, mid)


def ask_votes(tx, mid):
    for order in ("ab", "ba"):
        tx.enqueue("ranking", "vote", f"vote/{mid}/{order}", match=mid, order=order)


def record_round(tx, job, answer, replay):
    r = tx.s["research"]
    mid, action = job["data"]["match"], job["action"]
    match = r["matches"][mid - 1]
    require(mid == len(r["matches"]) and "record" not in match, "obsolete match")
    if action == "opening":
        match["opening"] = answer
        tx.enqueue("ranking", "reply", f"reply/{mid}", match=mid)
    elif action == "reply":
        match["reply"] = answer
        ask_votes(tx, mid)
    else:
        order = job["data"]["order"]
        require(order not in match["votes"], "duplicate vote")
        match["votes"][order] = dict(result=answer, job=job["id"])
        if len(match["votes"]) == 2:
            ab, ba = [match["votes"][k]["result"] for k in ("ab", "ba")]
            match["record"] = dict(id=match["id"], pair=match["pair"], ab=ab["vote"], ba=ba["vote"],
                                   judge="two separate tasks", reason=ab["reason"] + " / " + ba["reason"])
            table = rankings(r, replay)
            # A parallel review can place the study on hold after the votes were issued.
            excluded = dict(id=match["id"], pair=match["pair"], status="excluded", winner=None,
                            delta_first=0, reason="no longer eligible when the votes arrived")
            match["outcome"] = next((row for row in table["matches"] if row["id"] == match["id"]), excluded)
            tx.event("adjudicated", revision=tx.s["revision"], outcome=match["outcome"],
                     groups=table["groups"], coverage=table["coverage"])
