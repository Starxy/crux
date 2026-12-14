"""Domain event router. Handlers and their follow-ups commit in one transaction."""
from . import generation, meta, reflection, supervisor, tournament
from .providers import schema
from .review.contracts import require
from .tasks import Context


class Research(Context):
    def initialize(self):
        if "plan" in self.s:
            return
        self.s.update(plan=None, sources={r["id"]: r for r in self.cfg["sources"]},
                      direction=[], requested=[], retrieval=[], epoch=0, slots={}, ideas={},
                      reviews={}, edges={}, matches=[], feedback=[], overviews=[], citation_errors=[],
                      decisions=[], comparisons={}, expert=[], statistics=[], open_questions=[])
        self.enqueue("supervisor", "plan", "0")

    def request(self, job):
        if job.kind in {"search", "admit"}:
            return None
        if job.kind == "plan":
            return self.call(job, "Parse the research goal into a precise plan. Respect user constraints. "
                             "Identify evaluation criteria, priorities and concise public search queries. "
                             "Do not include private information in queries.",
                             schema(objective=str, boundaries=str, criteria=[str],
                                    queries=[str], priorities=[str]), output=750)
        if job.kind == "strategy":
            return supervisor.request(self, job)
        if job.role == "meta":
            return meta.request(self, job)
        if job.role in {"generation", "evolution"}:
            return generation.request(self, job)
        if job.role == "reflection":
            return reflection.request(self, job)
        if job.role in {"ranking", "proximity"}:
            return tournament.request(self, job)
        raise ValueError("unknown scientific task")

    def apply(self, job, answer):
        if job.kind == "plan":
            require(answer["criteria"], "empty plan")
            self.s["plan"] = answer
            for text in self.cfg["ideas"]:
                self.issue("expert", expert=text)
            methods = self.cfg["initial_methods"]
            for n in range(self.limits["initial"]):
                self.issue(methods[n % len(methods)])
        elif job.kind == "strategy":
            supervisor.apply(self, job, answer)
        elif job.role == "meta":
            meta.apply(self, job, answer)
        elif job.kind == "search":
            self.retrieved(job, answer)
        elif job.role in {"generation", "evolution"}:
            generation.apply(self, job, answer)
            hid = job.data["hid"]
            if hid in self.s["ideas"]:
                tournament.schedule_edges(self, hid)
        elif job.role == "reflection":
            reflection.apply(self, job, answer)
        elif job.kind == "admit":
            h = self.s["ideas"][job.data["hid"]]
            require(h["status"] == "reviewed" and h["elo"] is None, "candidate not newly reviewed")
            h.update(status="active", elo=1200.0)
            self.db.event("admitted", hid=h["id"], initial_elo=h["elo"])
        elif job.role in {"ranking", "proximity"}:
            tournament.apply(self, job, answer)
        else:
            raise ValueError("unknown scientific result")
