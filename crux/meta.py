"""Periodic system critique, recurrent review and the top-ten research overview."""
import time

from .evidence import CITATION, attribution
from .generation import check_grounding
from .proximity import neighborhoods
from .providers import schema
from .review.contracts import compact, require
from .tasks import brief
from .tournament import leaders

FEEDBACK = schema(patterns=[str], strengths=[str], actions=[str], gaps=[str])
OVERVIEW = schema(summary=str, directions=[str], limitations=[str], next_tests=[str], citations=[CITATION])


def critique_inputs(state):
    for hid, reviews in state["reviews"].items():
        for review in reviews:
            yield {"id": hid, **review}
    for mid, m in state["comparisons"].items():
        if m["closed"]:
            yield {"match": mid, "paired": m["pair"], "turns": m["turns"], "votes": m["votes"]}


def schedule_feedback(ctx):
    # Include everything, recursively summarize shards instead of silently dropping early reviews.
    cycle = len(ctx.s["feedback"]) + 1
    ctx.s["meta_parts"] = {}
    partition(ctx, cycle, 0, list(critique_inputs(ctx.s)))


def partition(ctx, cycle, level, rows):
    batches, size = [[]], 0
    for row in rows:
        n = len(compact(row))
        if batches[-1] and size+n > 36000:
            batches.append([])
            size = 0
        batches[-1].append(row)
        size += n
    require(level < 6, "feedback did not converge")
    for idx, batch in enumerate(batches):
        ctx.enqueue("meta", "meta", f"{cycle}:{level}:{idx}", cycle=cycle, level=level,
                    idx=idx, count=len(batches), material=batch)


def contact_options(state, ids):
    """Only names explicitly credited on work cited during review of the contenders."""
    options, seen = [], set()
    for hid in ids:
        for review in state["reviews"][hid]:
            for ref in review["answer"].get("citations", []):
                doc = state["sources"][ref["source"]]
                if attribution(ref, doc) in {"provided", "commentary"}:
                    continue
                for author in doc.get("authors", [])[:5]:
                    if author.casefold() not in seen:
                        options.append({"author":author, "source":doc["id"], "title":doc["title"],
                                        "id":f"A{len(options)+1}", "topic":ref["claim"]})
                        seen.add(author.casefold())
                        if len(options) == 30:
                            return options
    return options


def schedule_overview(ctx, *, final, reason=None):
    ids = leaders(ctx.s["ideas"], 10)
    ctx.enqueue("meta", "overview", len(ctx.s["overviews"])+1, finalists=ids, final=final,
                reason=reason, passages=ctx.documents(ctx.cfg["goal"]),
                authors=contact_options(ctx.s, ids) if final else [])


def request(ctx, job):
    d = job.data
    if job.kind == "meta":
        return ctx.call(job, "Distill shared lessons. Do not identify or rank individual candidates. "
                        "Include actionable guidance for generation, review and evolution.",
                        FEEDBACK, template="meta_review", fields={
                            "instructions":"Use both evaluations and actual tournament transcripts. "
                                           "Do not mistake consensus for evidence.",
                            "reviews":compact(d["material"])}, output=950)
    contenders = []
    for hid in d["finalists"]:
        h = ctx.s["ideas"][hid]
        contenders.append({"id":hid, "body":brief(h), "evidence":h.get("evidence"),
                           "potential_explanations":h.get("positive_observations", []),
                           "citation_checks":[r["answer"] for r in ctx.s["reviews"][hid]
                                              if r["kind"] == "evidence_review"],
                           "reviews":[r["answer"] for r in ctx.s["reviews"][hid]
                                      if r["kind"] in {"full","recurrent","expert_review"}][-3:]})
    authors = d.get("authors", [])
    shape, guidance = OVERVIEW, ""
    if authors:
        shape = schema(**OVERVIEW["properties"],
                       contacts=[schema(id=tuple(a["id"] for a in authors), reason=str)])
        guidance = (" Optionally suggest up to three candidate reviewers by author ID only. "
                    "Justify relevance from the cited work. Do not infer personal details, expertise "
                    "beyond that work, availability or endorsement. No duplicate IDs.")
    return ctx.call(job, "Include competing explanations and the proposed tests that distinguish them. "
                    "Cite only the supplied passages, distinguish prediction from actual evidence. "
                    "Flag missing evidence and unresolved objections. Give candidate IDs for each direction."
                    + guidance, shape, template="short_overview", context={"hypotheses":contenders,
                        "possible_reviewers":authors,
                        "related_ideas":neighborhoods(ctx.s["ideas"],ctx.s["edges"],d["finalists"]),
                        "sources":d["passages"], "stage":"final" if d["final"] else "interim"},
                    output=1800)


def apply(ctx, job, answer):
    s, d = ctx.s, job.data
    if job.kind == "overview":
        require(answer["directions"] and answer["next_tests"], "incomplete overview")
        a = check_grounding(ctx, job, answer)
        options = {v["id"]:v for v in d.get("authors", [])}
        ids = [c["id"] for c in a.get("contacts", [])]
        require(set(ids) <= options.keys() and len(set(ids)) == len(ids) <= 3,
                "invalid suggested reviewers")
        contacts = [{**options[v["id"]], "reason":v["reason"]} for v in a.get("contacts", [])]
        s["overviews"].append({"final":d["final"], "ids":d["finalists"], "contacts":contacts,
                               "at_match":len(s["matches"]), "answer":a})
        if d["final"]:
            if s.get("shortfall"):
                s.update(phase="insufficient", stop="coverage_shortfall", limit_reached=d["reason"])
            else:
                s.update(phase="completed", stop=d["reason"])
        return
    require(answer["actions"], "empty system feedback")
    if d["count"] > 1:
        s["meta_parts"][str(d["idx"])] = answer
        if len(s["meta_parts"]) == d["count"]:
            notes = [s["meta_parts"][str(i)] for i in range(d["count"])]
            s["meta_parts"] = {}
            partition(ctx, d["cycle"], d["level"]+1, notes)
        return
    s["feedback"].append({"version":d["cycle"], "at_match":len(s["matches"]),
                          "epoch":s["epoch"], "time":time.time(),
                          "active_seconds":ctx.limits["max_seconds"]-ctx.db.seconds_left(), **answer})
    s["feedback_pending"] = False
    ids = leaders(s["ideas"], 1)
    if ids:
        hid = ids[0]
        debates = [{"turns": m["turns"]} for m in s["comparisons"].values()
                   if m["closed"] and hid in m["pair"]]
        ctx.enqueue("reflection", "recurrent", f"{hid}:{d['cycle']}", hid=hid,
                    debates=debates[-2:], passages=ctx.documents(s["ideas"][hid]["body"]["hypothesis"]))
    ctx.db.event("feedback_published", version=d["cycle"], epoch=s["epoch"])
