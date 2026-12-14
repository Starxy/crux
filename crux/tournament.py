"""Goal-conditioned similarity, coverage-aware matchmaking and reversible Elo history."""
import itertools
import re
from collections import Counter

from .proximity import edge_id
from .providers import schema
from .review.contracts import compact, digest, require
from .tasks import brief, summary


def schedule_edges(ctx, hid):
    """A new immutable vertex creates exactly one task for each block of prior vertices."""
    other = sorted(h for h in ctx.s["ideas"] if h != hid)
    for i in range(0, len(other), 6):
        ctx.enqueue("proximity", "neighbors", f"{hid}:{i}", hid=hid, others=other[i:i+6])


def leaders(ideas, k=None):
    entrants = [a for a in ideas.values() if a["status"] == "active" and a["games"]]
    entrants.sort(key=lambda a: (-a["elo"], a["created"], a["id"]))
    return [a["id"] for a in entrants[:k]]


def direction(statement):
    # The direct-comparison prompt contains two different terminators.
    marker = r"\bbetter\s+(?:idea|hypothesis)\s*:\s*"
    clean = statement.lower().strip().replace("*", "").replace("'", "").replace('"', "")
    if len(re.findall(marker,clean)) != 1 or re.search(r"\babstain(?:ed|ing)?\b|弃权",clean):
        return None
    match = re.search(marker + r"(?:([12])|<([12])>)[.。! ]*\Z", clean)
    if not match or re.search(r"\b(?:no|not|never)\s*\Z",clean[:match.start()]):
        return None
    return int(match[1] or match[2])


def outcome(votes):
    if not votes or None in votes:
        return "invalid", None
    if len(set(votes)) != 1:
        return "disputed", None
    return "scored", votes[0]


def points(winner, loser, k=24):
    delta = k / (1 + 10 ** ((winner - loser) / 400))
    return round(winner + delta, 6), round(loser - delta, 6)


def choose_pair(ideas, matches, edges, *, top, floor, cap, epoch=0, seed=42, semantic=True):
    """Priority for missing games, then a leading debate, then new, close opponents."""
    pool = [a for a in ideas.values() if a["status"] == "active" and a["games"] < cap]
    fav = set(leaders(ideas, top))
    repeats = Counter(edge_id(*m["pair"]) for m in matches)
    debated = any(m["mode"] == "ranking_debate" and m["epoch"] == epoch
                  and m["status"] == "scored" for m in matches)
    candidates = []
    for a, b in itertools.combinations(pool, 2):
        left, right = a["id"], b["id"]
        key = edge_id(left, right)
        if key not in edges:
            continue
        high = {left, right} <= fav
        missing = sum(max(0, floor-x["games"]) for x in (a, b))
        proximity = edges[key]["score"]/100 if semantic else 0
        closeness = 1 / (1 + abs(a["elo"]-b["elo"]) / 100)
        recency = sum(1/(1+x["games"]) for x in (a, b))
        strength = sum(i in fav for i in (left, right))
        value = 3*proximity + closeness + recency + .35*strength - 1.25*repeats[key]
        salt = digest([seed, len(matches), key])
        pair = list(sorted((left, right), reverse=int(salt[0], 16) % 2 == 0))
        priority = (missing, int(high and not debated), value, salt)
        candidates.append((priority, {"pair": pair, "mode": "ranking_debate" if high else "pairwise",
                                      "epoch": epoch, "missing": missing, "similarity": proximity,
                                      "repeats": repeats[key], "priority": round(value, 4)}))
    return max(candidates, key=lambda pair: pair[0])[1] if candidates else None


def start(ctx, pairing):
    s = ctx.s
    mid = f"M{len(s['comparisons'])+1}"
    swap = pairing["mode"] == "ranking_debate" and ctx.cfg["swap_top"]
    s["comparisons"][mid] = {**pairing, "id": mid, "swap": swap, "turns": [[], []],
                              "votes": [], "closed": False}
    ctx.enqueue("ranking", pairing["mode"], f"{mid}:0:1", match=mid, side=0, turn=1)
    ctx.db.event("paired", match=mid, swap=swap, **pairing)


def shared_guidance(state):
    """Pass general feedback to judges without exposing structural rank and ballot identifiers."""
    latest = state["feedback"][-1] if state["feedback"] else {}
    notes = state["direction"][-5:] + latest.get("actions",[]) + latest.get("gaps",[])
    unsafe = re.compile(r"(?i)(?:[HM]\d+|\belo\b|better\s+(?:idea|hypothesis)\s*[:：]|排名|胜者|第[一二三\d]+名)")
    return [note for note in notes if not unsafe.search(note)][:8]


def anonymous_reviews(ctx, hid):
    # Hide the author, proposal ID, rating, win count, and every previous pair result.
    entries = ctx.s["reviews"][hid]
    reviews = [{"type": r["kind"], "assessment": r["answer"]}
               for r in entries if r["kind"] in ("full", "screen", "simulation", "expert_review")]
    for review in entries:
        if review["kind"] == "evidence_review":
            reviews.append({"type":"citation check", "findings":[
                {"claim":review["claims"][c["id"]]["claim"], "verdict":c["verdict"], "reason":c["reason"]}
                for c in review["answer"]["checks"]]})
    issues = [r["answer"] for r in entries if (r["kind"] == "verify" and
              r["answer"]["verdict"] != "plausible") or
              (r["kind"] == "observation" and r["answer"]["conclusion"] != "neutral")]
    return compact({"reviews": reviews, "caveats": issues})


def request(ctx, job):
    d, s = job.data, ctx.s
    if job.kind == "neighbors":
        return ctx.call(job, "Estimate scientific proximity to the anchor under the stated goal, "
                        "considering mechanism, prediction and test, not merely shared vocabulary. "
                        "For each listed ID exactly once give an integer score from 0 (unrelated) "
                        "to 100 (equivalent) and the decisive similarity or difference.",
                        schema(edges=[schema(id=str, score=int, reason=str)]), output=1050,
                        isolated=True, context={"goal":ctx.cfg["goal"], "criteria":ctx.cfg["criteria"],
                                 "constraints":ctx.cfg["constraints"],
                                 "anchor": summary(s["ideas"][d["hid"]]),
                                 "others": {i: summary(s["ideas"][i]) for i in d["others"]}})
    m = s["comparisons"][d["match"]]
    a, b = m["pair"][:: -1 if d["side"] else 1]
    left, right = (anonymous_reviews(ctx, h) for h in (a, b))
    fields = {"hypothesis 1": compact(brief(s["ideas"][a])), "hypothesis 2": compact(brief(s["ideas"][b])),
              "review 1": left, "review1": left, "review 2": right,
              "notes": "Respect evidence limits. Consider these shared caveats critically. "
                       + compact(shared_guidance(s))}
    n, last = d["turn"], ctx.limits["debate_turns"]
    terminal = job.kind == "pairwise" or n == last
    instructions = ("Write one concise panel contribution for this turn. "
                    "Do not refer to earlier competitions, identities or hidden preferences. ")
    if terminal:
        instructions += ("This is the final turn. End statement with exactly 'better idea: 1' or "
                         "'better idea: 2'. If neither is defensible, end with ABSTAIN.")
    else:
        instructions += (f"Turn {n} of {last}. Address one substantive disagreement or propose "
                         "a discriminating test. Defer the verdict to the final turn.")
    return ctx.call(job, instructions, schema(statement=str), template=job.kind, fields=fields,
                    context={"transcript": m["turns"][d["side"]]}, output=650, isolated=True)


def apply(ctx, job, answer):
    d, s = job.data, ctx.s
    if job.kind == "neighbors":
        rows = answer["edges"]
        require(sorted(e["id"] for e in rows) == sorted(d["others"]), "incomplete proximity graph")
        for row in rows:
            key = edge_id(d["hid"], row["id"])
            require(key not in s["edges"] and 0 <= row["score"] <= 100, "invalid proximity score")
            s["edges"][key] = {"score": row["score"], "reason": row["reason"], "task": job.key}
        return
    mid, side, n = d["match"], d["side"], d["turn"]
    m = s["comparisons"][mid]
    turns = m["turns"][side]
    require(not m["closed"] and len(turns) == n - 1 and len(m["votes"]) == side, "duplicate turn")
    turns.append(answer["statement"])
    if job.kind == "ranking_debate" and n < ctx.limits["debate_turns"]:
        ctx.enqueue("ranking", job.kind, f"{mid}:{side}:{n+1}", match=mid, side=side, turn=n+1)
        return
    winner = direction(turns[-1])
    position = m["pair"][::-1] if side else m["pair"]
    m["votes"].append(position[winner-1] if winner else None)
    if m["swap"] and not side:
        ctx.enqueue("ranking", job.kind, f"{mid}:1:1", match=mid, side=1, turn=1)
        return
    close(ctx, m)


def close(ctx, m):
    require(not m["closed"], "match already counted")
    s = ctx.s
    status, win = outcome(m["votes"])
    pair = m["pair"]
    before = {i: s["ideas"][i]["elo"] for i in pair}
    if any(s["ideas"][i]["status"] != "active" for i in pair):
        win, status = None, "withdrawn"
    if win:
        lose = next(i for i in pair if i != win)
        a, b = s["ideas"][win], s["ideas"][lose]
        require(max(a["games"], b["games"]) < ctx.limits["max_matches_per_idea"], "game cap")
        a["elo"], b["elo"] = points(a["elo"], b["elo"])
        a["wins"] += 1
        a["games"] += 1
        b["games"] += 1
    m["closed"] = True
    record = {k: m[k] for k in ("id","epoch","pair","mode","votes")}
    record.update(winner=win, status=status, before=before,
                  after={i: s["ideas"][i]["elo"] for i in pair})
    record["leader"] = next(iter(leaders(s["ideas"])), None)
    s["matches"].append(record)
    ctx.db.event("match_closed", match_id=m["id"], status=status, winner=win)
