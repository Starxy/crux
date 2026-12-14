"""Causal samples of the best available proposal at predeclared call budgets."""
from .review.contracts import digest, require
from .tournament import leaders


def next_point(s):
    points = s["spec"].get("checkpoints", [])
    n = len(s.get("series", []))
    return points[n] if n < len(points) else None


def reached(s):
    at = next_point(s)
    return at is not None and s["used"]["calls"] >= at


def body(s, selected):
    if selected is None:
        return None
    if s["spec"]["mode"] == "single":
        return s["notebook"][int(selected[1:])-1]["proposal"]
    return s["ideas"][selected]["body"]


def capture(db):
    """Call only at a quiescent barrier. No future completions can enter a sample."""
    s = db.state
    while (at := next_point(s)) is not None:
        if s["used"]["calls"] < at and s["phase"] not in {"completed", "insufficient"}:
            return
        require(not s["used"]["held"] and not db.unresolved(), "unsettled requests at checkpoint")
        require(s["used"]["calls"] <= at, "exceeded sample budget")
        rank = leaders(s["ideas"])
        selected = next(iter(rank), None)
        n = len(s.get("notebook", []))
        if s["spec"]["mode"] == "single":
            selected = f"V{n}" if n else None
        top = [s["ideas"][i]["elo"] for i in rank[:10]]
        point = {"budget":at, "used":dict(s["used"]), "selected":selected,
                 "proposal_hash":digest(body(s, selected)), "phase":s["phase"],
                 "drafts":n, "ideas":len(s["ideas"]), "ranked":len(rank),
                 "matches":len(s["matches"]), "feedback":len(s["feedback"]),
                 "valid":sum(m["status"] == "scored" for m in s["matches"]),
                 "top_elo":top[0] if top else None,
                 "mean_top_10":round(sum(top)/len(top), 4) if top else None}
        s.setdefault("series", []).append(point)
        db.event("budget_point", point=point)


def verify(s, events):
    if not s["spec"].get("checkpoints"):
        return
    saved = s.get("series", [])
    points, calls, total, running = [], 0, 0, {}
    for event in events:
        kind, data = event["kind"], event["data"]
        if kind == "dispatch":
            running[data["attempt"]] = data["reserved"]
            calls += int(data["reserved"] > 0)
        elif kind == "result":
            held = running.pop(data["attempt"])
            total += data["usage"].get("total_tokens", held)
        elif kind == "budget_point":
            p = data["point"]
            require(not running and p["used"]["held"] == 0 and
                    (p["used"]["calls"],p["used"]["tokens"]) == (calls,total),
                    "checkpoint before settlement")
            require(p["budget"] >= calls and (p["budget"] == calls or
                    p["phase"] in {"completed", "insufficient"}), "wrong checkpoint budget")
            require(digest(body(s,p["selected"])) == p["proposal_hash"], "changed frozen proposal")
            points.append(p)
    limits = s["spec"]["checkpoints"]
    require(saved == points and [p["budget"] for p in saved] == limits[:len(saved)],
            "changed checkpoints")
    if s["phase"] in {"completed", "insufficient"}:
        require(len(points) == len(limits), "missing checkpoints")
