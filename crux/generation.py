"""Distinct generation strategies and immutable child hypotheses."""
from .evidence import CITATION, citations
from .proximity import representatives, signature
from .providers import schema
from .review.contracts import compact, require, Invalid
from .tasks import PROPOSAL, brief, summary


def request(ctx, job):
    s, d, kind = ctx.s, job.data, job.kind
    slot = s["slots"][d["hid"]]
    recent = [summary(i) for i in list(s["ideas"].values())[-12:]]
    base = "Return one concrete hypothesis and a discriminating test with a strong control. "
    docs = d.get("passages", [])
    if kind == "read":
        return ctx.call(job, "Summarize the supplied articles, chronology, counterevidence and gaps. "
                        "Mark missing sources. Do not treat abstracts as full papers.",
                        schema(findings=str, gaps=[str], citations=[CITATION]), context=docs, output=750)
    if kind == "literature":
        return ctx.call(job, base + "Rely only on the source snapshot, even if incomplete.",
                        PROPOSAL, template="literature",
                        fields={"source_hypothesis": compact(recent) if recent else "None",
                                "instructions": "Distinguish prior knowledge from the proposed advance.",
                                "articles_with_reasoning": compact({"analysis": slot["reading"], "sources": docs})})
    if kind == "generation_debate":
        n, last = d["turn"], ctx.limits["debate_turns"]
        instruction = f"Turn {n} of {last}. Simulate one new expert contribution. "
        if n == 1:
            shape = schema(contribution=str, alternatives=[str])
            instruction += "List exactly three distinct alternatives in alternatives."
        elif n < last:
            shape = schema(contribution=str)
            instruction += "Critique earlier ideas, resolve one ambiguity and update the leading proposal."
        else:
            shape = schema(contribution=str, proposal=PROPOSAL)
            instruction += "Conclude with HYPOTHESIS in contribution and put the result in proposal."
        return ctx.call(job, instruction, shape, template=kind,
                        fields={"reviews_overview": compact(s["feedback"][-1:]),
                                "instructions": "Compare rival mechanisms and avoid unsupported claims.",
                                "transcript": compact(slot["turns"])}, output=1400 if n == last else 650)
    if kind == "premises":
        return ctx.call(job, "Identify distinct intermediate assumptions which, if true, "
                        "would explain the goal. State an observable test for each.",
                        schema(assumptions=[schema(premise=str, prediction=str)]),
                        context={"previous": recent}, output=650)
    if kind == "subpremises":
        return ctx.call(job, "Reason conditionally one level deeper. For each intermediate assumption "
                        "identify a more fundamental, separately testable condition.",
                        schema(conditions=[schema(parent=str, condition=str, discriminant=str)]),
                        context=slot["premises"], output=750)
    if kind == "assumptions":
        return ctx.call(job, base + "Combine the condition chain, identifying the weakest link.",
                        PROPOSAL, context={"chain": slot["premises"], "subclaims": slot["subpremises"],
                                           "sources": docs})
    if kind == "expand":
        return ctx.call(job, base + "Explore a neglected direction, avoiding the dominant clusters. "
                        "Use the overview and feedback selectively, not as ground truth.", PROPOSAL,
                        context={"prior": recent, "overview": s["overviews"][-1:], "sources": docs,
                                 "cluster_representatives":[summary(s["ideas"][i])
                                                            for i in representatives(s)[:10]]})
    if kind == "expert":
        return ctx.call(job, "Structure the supplied scientist proposal without changing its claims. "
                        "Mark missing details as unspecified. Do not invent evidence.",
                        PROPOSAL, context={"scientist_submission": d["text"]})
    parents = [brief(s["ideas"][i]) for i in slot["parents"]]
    if kind == "query":
        return ctx.call(job, "Identify a key weakness in the leading idea and give one concise "
                        "public bibliographic query to find disconfirming evidence.",
                        schema(weakness=str, query=str), context=parents, output=350)
    templates = {"grounding": "literature", "feasibility": "feasibility", "combine": "short_combine",
                 "simplify": "short_simplify", "out_of_box": "out_of_box"}
    instruction = {
        "grounding": "Repair the identified gap using relevant literature. Avoid citation laundering.",
        "feasibility": "Improve feasibility, explicitly resolving weak premises.",
        "inspiration": "Borrow a useful principle from a leading idea, applying it in a different context.",
        "combine": "Integrate genuinely complementary mechanisms into one test.",
        "simplify": "Find the smallest decisive test and eliminate gratuitous assumptions.",
        "out_of_box": "Develop an alternative by analogy and state where the analogy may fail.",
    }[kind]
    fields = {"hypothesis": compact(parents[0]), "hypotheses": compact(parents),
              "Hypothesis1": compact(parents[0]), "Hypothesis2": compact(parents[-1]),
              "Hypothesis3": compact(parents[0]), "source_hypothesis": compact(parents),
              "instructions": instruction, "articles_with_reasoning": compact(docs)}
    critique = [r for i in slot["parents"] for r in s["reviews"][i]
                if r["kind"] in {"full", "expert_review", "recurrent", "simulation",
                                 "evidence_review", "verify", "observation"}]
    return ctx.call(job, base + instruction + " Identify necessary revisions. Re-establish each citation.",
                    PROPOSAL, template=templates.get(kind), fields=fields,
                    context={"parents": parents, "critiques": critique, "gap": slot.get("query"),
                             "sources": docs if kind != "grounding" else []})


def check_grounding(ctx, job, answer):
    """Keep a rejected citation for audit, never recycle it into the evidence ledger."""
    valid = []
    for ref in answer.get("citations", []):
        try:
            citations([ref], job.data.get("passages", []))
        except Invalid:
            ctx.s["citation_errors"].append({"task": job.key, "reference": ref})
        else:
            valid.append(ref)
    return {**answer, "citations": valid} if "citations" in answer else answer


def apply(ctx, job, answer):
    s, d, k = ctx.s, job.data, job.kind
    hid = d["hid"]
    slot = s["slots"][hid]
    if k == "read":
        slot["reading"] = check_grounding(ctx, job, answer)
        ctx.enqueue("generation", "literature", hid, **d)
        return
    if k == "generation_debate":
        n = d["turn"]
        if n == 1:
            require(len(answer["alternatives"]) == len(set(answer["alternatives"])) == 3,
                    "expected three alternatives")
        slot["turns"].append(answer)
        if n < ctx.limits["debate_turns"]:
            ctx.enqueue("generation", k, f"{hid}:{n+1}", hid=hid, turn=n+1)
            return
        require("HYPOTHESIS" in answer["contribution"], "unfinished generation debate")
        answer = answer["proposal"]
    if k in {"premises", "subpremises"}:
        require(any(answer.values()), "empty assumption chain")
        slot[k] = answer
        if k == "premises":
            ctx.enqueue("generation", "subpremises", hid, hid=hid)
        else:
            ctx.enqueue("generation", "assumptions", hid, hid=hid,
                        passages=ctx.documents(ctx.cfg["goal"]))
        return
    if k == "query":
        slot["query"] = answer
        ctx.evidence_task("evolution", "grounding", hid, answer["query"], hid=hid)
        return
    body = check_grounding(ctx, job, answer)
    require(hid not in s["ideas"], "existing hypothesis")
    fingerprint = signature(body)
    same = next((i for i, h in s["ideas"].items() if signature(h["body"]) == fingerprint), None)
    s["ideas"][hid] = {"id": hid, "origin": slot["origin"], "method": slot["method"],
                       "parents": slot["parents"], "body": body, "created": len(s["ideas"]),
                       "status": "duplicate" if same else "screening", "duplicate_of": same,
                       "elo": None, "games": 0, "wins": 0}
    s["reviews"][hid] = []
    ctx.db.event("hypothesis_created", hid=hid, method=slot["method"], duplicate_of=same)
    if not same:
        ctx.enqueue("reflection", "screen", hid, hid=hid)
