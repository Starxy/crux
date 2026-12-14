"""Bind derived state to individual immutable receipts and dispatch events."""
from .proximity import edge_id
from .review.contracts import require


def verify(s, jobs, completed, events):
    require(s["plan"] == completed.get("plan:0"), "plan differs from receipt")
    sources = {item["id"]:item for item in s["spec"]["sources"]}
    expected_edges, turns, feedback, decisions = {}, {}, {}, {}
    reviews, overviews, created = set(), [], []
    slots = {}
    for event in events:
        data = event["data"]
        if event["kind"] == "idea_requested":
            slots[data["hid"]] = (data["method"],data["parents"])
        if event["kind"] == "hypothesis_created":
            created.append(data["hid"])
        if event["kind"] != "result" or data["status"] != "done":
            continue
        key = data["key"]
        job, answer = jobs[key], completed[key]
        d, kind = job["data"], job["kind"]
        if kind == "search":
            for item in answer["documents"]:
                sources.setdefault(item["id"], item)
        elif kind == "neighbors":
            for row in answer["edges"]:
                symbol = edge_id(d["hid"],row["id"])
                require(symbol not in expected_edges, "duplicate edge receipt")
                expected_edges[symbol] = {"task":key, "score":row["score"], "reason":row["reason"]}
        elif kind in {"ranking_debate","pairwise"}:
            panel = s["comparisons"][d["match"]]
            require(panel["mode"] == kind, "changed comparison receipt")
            log = turns.setdefault(d["match"], [[],[]])[d["side"]]
            require(len(log)+1 == d["turn"], "out of order debate receipt")
            log.append(answer["statement"])
        elif kind == "meta" and d["count"] == 1:
            feedback[d["cycle"]] = answer
        elif kind == "strategy":
            decisions[len(decisions)+1] = answer
        elif kind == "overview":
            overviews.append((d["final"], d["finalists"]))
        elif job["role"] == "reflection":
            reviews.add((d["hid"], kind, key))
    require(sources == s["sources"], "source differs from receipt")
    require(s["edges"] == expected_edges, "graph differs from receipt")
    require(slots == {i:(a["method"],a["parents"]) for i,a in s["slots"].items()},
            "changed generation receipt")
    require(sorted(s["ideas"], key=lambda i:s["ideas"][i]["created"]) == created,
            "missing or reordered hypothesis receipt")
    for mid,panel in s["comparisons"].items():
        require(panel["turns"] == turns.get(mid,[[],[]]), "transcript differs from receipt")
    delivered = [(hid,row["kind"],row["key"]) for hid,log in s["reviews"].items()
                 for row in log if row["kind"] != "expert_review"]
    require(len(delivered) == len(reviews) and set(delivered) == reviews, "incorrect review receipts")
    require(overviews == [(r["final"],r["ids"]) for r in s["overviews"]],
            "changed overview receipt")
    for expected, actual in ((feedback,s["feedback"]), (decisions,s["decisions"])):
        require(len(expected) == len(actual), "missing policy receipt")
        for i,row in enumerate(actual,1):
            require(expected[i].items() <= row.items(), "feedback or decision differs from receipt")
    require(s["expert"] == [e["data"]["submission"] for e in events if e["kind"] == "expert"],
            "changed expert receipt")
