"""A serial investigator with a persistent draft, self-critique and working notebook."""
from .generation import check_grounding
from .providers import schema
from .review.contracts import require
from .science import Research
from .tasks import PROPOSAL


class Single(Research):
    def initialize(self):
        super().initialize()
        self.s.setdefault("notebook", [])

    def refill(self):
        if self.db.pending(running=True):
            return
        if self.s["used"]["calls"] >= self.limits["max_calls"]:
            ok = bool(self.s["notebook"])
            self.s.update(phase="completed" if ok else "insufficient", stop="max_calls")
            return
        history = self.s["notebook"]
        query = history[-1]["query"] if history else next(iter(self.s["plan"]["queries"]), self.cfg["goal"])
        self.evidence_task("generation", "single_revision", str(len(history)+1), query)

    def request(self, job):
        if job.kind != "single_revision":
            return super().request(job)
        history = self.s["notebook"]
        left = self.limits["max_calls"] - self.s["used"]["calls"]
        material = {"past_work":history[-1:], "sources":job.data["passages"],
                    "provided_ideas":self.cfg["ideas"], "remaining_calls_including_this_one":left}
        return self.call(job, "You are the sole investigator with a renewable research notebook. "
                         "Choose your best use of this iteration. Explore alternatives, compare rival "
                         "explanations, challenge the strongest prior idea, check evidence or simplify "
                         "a decisive test. Consider the full research criteria. Return the best current "
                         "standalone proposal even if retaining it. Recheck citations against current "
                         "sources. Record the most important objection, unresolved issues and useful "
                         "past discoveries in a concise cumulative notebook. Give a next action and "
                         "a short public search query. Keep identifiers and process labels out of the proposal.",
                         schema(proposal=PROPOSAL, critique=str, notebook=str, next_action=str, query=str),
                         context=material, output=1550)

    def apply(self, job, answer):
        if job.kind == "search":
            self.retrieved(job, answer)
        elif job.kind == "plan":
            require(answer["criteria"], "empty plan")
            self.s["plan"] = answer
        else:
            require(job.kind == "single_revision", "unexpected baseline action")
            clean = check_grounding(self, job, answer["proposal"])
            self.s["notebook"].append({**answer, "proposal":clean})
            self.db.event("revision", key=job.key, number=len(self.s["notebook"]))
