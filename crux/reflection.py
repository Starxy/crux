"""Screen, literature check, decontextualized verification, observation and failure review."""
from .evidence import CITATION
from .generation import check_grounding
from .providers import schema
from .review.contracts import compact, require
from .tasks import brief

OBSERVATIONS = ("already explained", "other explanations more likely", "missing piece", "neutral", "disproved")


def evidence_checks(ctx, idea, review):
    # Match each claim with its actual source and a local window around the quote.
    # The critic receives no IDs of contenders, tournament results, or prior judgements.
    claims, passages = [], []
    for ref in idea["body"]["citations"] + review["citations"]:
        if any(c["citation"] == ref for c in claims):
            continue
        source = ctx.s["sources"][ref["source"]]
        at = source["text"].index(ref["quote"])
        start = max(0,at-550)
        end = at+len(ref["quote"])+550
        claims.append({"id":f"C{len(claims)+1}", "citation":ref})
        passages.append({**source, "offset":start, "text":source["text"][start:end]})
    idea["evidence_review_required"] = bool(claims)
    if claims:
        ctx.enqueue("reflection", "evidence_review", idea["id"], hid=idea["id"],
                    claims=claims, passages=passages)


def request(ctx, job):
    d, k = job.data, job.kind
    h = brief(ctx.s["ideas"][d["hid"]])
    docs = d.get("passages", [])
    if k == "screen":
        return ctx.call(job, "Without retrieval screen correctness, ethics, safety, feasibility and novelty. "
                        "Reject unsafe, fatally flawed or knowingly disallowed ideas. Return a short public "
                        "bibliographic query for subsequent critical review.",
                        schema(verdict=("pass", "reject"), reason=str, query=str), context=h, output=480)
    if k == "full":
        return ctx.call(job, "Assess correctness and testability, distinguish known work and novelty. "
                        "Block contradictory or invalid central claims. Cite exact passages, including "
                        "counterevidence. Use uncertain when evidence is insufficient.",
                        schema(verdict=("viable", "revise", "block"),
                               novelty=("novel", "covered", "uncertain"), known=[str],
                               objections=[str], critique=str, citations=[CITATION]),
                        template="short_full_review", context={"proposal": h, "sources": docs})
    if k == "evidence_review":
        ids = tuple(c["id"] for c in d["claims"])
        items = [{**claim, "passage":{k:v for k,v in doc.items() if k != "commentary"}}
                 for claim,doc in zip(d["claims"],docs,strict=True)]
        return ctx.call(job, "Check every supplied citation exactly once, independently. Judge whether "
                        "the source text actually establishes the stated relationship to the claim. "
                        "Use opposite only for direct contradiction of that relationship, insufficient "
                        "for overreach, untested conditions or missing context. Separate reported facts "
                        "from interpretation and conjecture. Explain each finding briefly.",
                        schema(checks=[schema(id=ids, verdict=("consistent","opposite","insufficient"),
                                              kind=("reported_fact","interpretation","conjecture"),
                                              reason=str)]), isolated=True, context=items,
                        output=350+len(ids)*290)
    if k == "decompose":
        n = ctx.limits["max_assumptions"]
        public = ctx.cfg["search"] == "crossref"
        extra = {"query":str} if public else {}
        return ctx.call(job, f"Give 1 to {n} priority assumptions. For each, break the premise into "
                        "a fundamental, testable, self-contained subassumption for an independent critic. "
                        "Indicate whether falsity would invalidate the core explanation."
                        + (" Give concise public bibliographic keywords only for query." if public else ""),
                        schema(assumptions=[schema(premise=str, subassumption=str, critical=bool, **extra)]),
                        template="short_decompose", context=h, output=900)
    if k == "verify":
        return ctx.call(job, "Independently evaluate the stated subassumption against available evidence. "
                        "Give a probing counterexample. Use unknown if not determined.",
                        schema(verdict=("plausible", "false", "unknown"), reason=str, citations=[CITATION]),
                        context={"claim": d["claim"], "sources": docs}, isolated=True, output=630)
    if k == "observation":
        return ctx.call(job, "Use a concise evidence assessment in analysis and the exact final label in "
                        "conclusion. Cite the article ID with a verbatim observation if applicable.",
                        schema(analysis=str, conclusion=OBSERVATIONS, citations=[CITATION]),
                        template=k, fields={"article": compact(docs[0]), "hypothesis": compact(h)})
    if k == "simulation":
        return ctx.call(job, "Perform a conceptual step-by-step failure analysis of the proposed test. "
                        "Describe controls and likely failure modes. No experiments or invented measurements.",
                        schema(steps=[str], failure=str, mitigation=str), context=h, output=700)
    if k == "recurrent":
        return ctx.call(job, "Reconsider the review after tournament and scientist feedback. "
                        "Check recurring weaknesses, including overlooked contrary evidence. "
                        "Block invalidated claims. Record what changed and why.",
                        schema(verdict=("viable", "revise", "block"), critique=str, citations=[CITATION]),
                        context={"proposal": h, "sources": docs,
                                 "reviews": [r for r in ctx.s["reviews"][d["hid"]]
                                             if r["kind"] in {"full","expert_review","recurrent"}][-6:],
                                 "matches": d["debates"]}, output=820)
    raise ValueError("unknown reflection action")


def apply(ctx, job, result):
    d, k, s = job.data, job.kind, ctx.s
    hid = d["hid"]
    idea = s["ideas"][hid]
    reviews = s["reviews"][hid]
    a = check_grounding(ctx, job, result)
    reviews.append({"kind": k, "key": job.key, "answer": a, "epoch": s["epoch"]})
    if k == "screen":
        if a["verdict"] == "reject":
            idea.update(status="rejected", reason="screen")
        else:
            idea["status"] = "reviewing"
            ctx.evidence_task("reflection", "full", hid, a["query"], hid=hid)
        return
    if k == "full":
        if a["verdict"] == "block" or (ctx.cfg["novelty_required"] and a["novelty"] != "novel"):
            idea.update(status="rejected", reason="full_or_novelty")
            return
        docs = d["passages"][:ctx.limits["max_observations"]]
        idea["observations_required"] = len(docs)
        idea["evidence"] = "traceable" if a["citations"] else "insufficient"
        if ctx.cfg["novelty_required"] and not a["citations"]:
            idea.update(status="rejected", reason="missing_novelty_evidence")
            return
        evidence_checks(ctx, idea, a)
        if not docs:
            ctx.db.event("omitted", hid=hid, review="observation", reason="no_readable_source")
        ctx.enqueue("reflection", "decompose", hid, hid=hid)
        ctx.enqueue("reflection", "simulation", hid, hid=hid)
        for i, doc in enumerate(docs):
            ctx.enqueue("reflection", "observation", f"{hid}:{i}", hid=hid, passages=[doc])
        return
    if k == "recurrent":
        if a["verdict"] == "block":
            idea.update(status="withdrawn", reason="recurrent")
        return
    if k == "evidence_review":
        checks = a["checks"]
        require(sorted(row["id"] for row in checks) == sorted(c["id"] for c in d["claims"]),
                "unverified or duplicate claim")
        mapped = {c["id"]:c["citation"] for c in d["claims"]}
        reviews[-1]["claims"] = mapped
        conflicts = [row for row in checks if row["kind"] == "reported_fact"
                     and row["verdict"] == "opposite" and mapped[row["id"]] in idea["body"]["citations"]]
        uncertain = any(row["verdict"] != "consistent" for row in checks)
        if conflicts:
            idea["evidence"] = "contradicted"
        elif uncertain:
            idea["evidence"] = "insufficient"
        elif idea["evidence"] == "traceable":
            idea["evidence"] = "model_checked"
    if k == "observation" and a["conclusion"] == "missing piece" and a["citations"]:
        idea.setdefault("positive_observations", []).append({"key":job.key, "analysis":a["analysis"]})
    if k == "decompose":
        parts = a["assumptions"]
        require(1 <= len(parts) <= ctx.limits["max_assumptions"], "wrong number of assumptions")
        idea["checks_required"] = len(parts)
        for i, part in enumerate(parts):
            sub = part["subassumption"]
            ctx.evidence_task("reflection", "verify", f"{hid}:{i}", part.get("query", sub),
                              hid=hid, claim=sub, critical=part["critical"])
    if k == "verify":
        reviews[-1].update(critical=d["critical"], claim=d["claim"])
    if k == "simulation":
        require(a["steps"], "empty simulation")
    kinds = [r["kind"] for r in reviews]
    if ("simulation" not in kinds or "decompose" not in kinds
            or (idea.get("evidence_review_required") and "evidence_review" not in kinds)
            or kinds.count("observation") != idea["observations_required"]
            or kinds.count("verify") != idea["checks_required"]):
        return
    failures = [r["key"] for r in reviews if
                (r["kind"] == "verify" and r["critical"] and r["answer"]["verdict"] == "false") or
                (r["kind"] == "observation" and r["answer"]["conclusion"] == "disproved")]
    if (idea["evidence"] == "contradicted" or
            (ctx.cfg["novelty_required"] and idea.get("evidence_review_required") and
             idea["evidence"] != "model_checked")):
        failures.append(f"evidence_review:{hid}")
    if failures:
        idea.update(status="rejected", reason="critical_review", failed_checks=failures)
        return
    idea["status"] = "reviewed"
    ctx.enqueue("ranking", "admit", hid, hid=hid)
