"""Exercises the public task protocol without an LLM or remote tools."""
from pathlib import Path
import tempfile
import unittest

from crux.config import prepare
from crux.providers import Reply
from crux.science import Research
from crux.store import Store

DOC = {"id":"S1", "title":"Synthetic observation", "access":"provided",
       "url":"local:fixture", "locator":"case 1", "text":"Lower errors after iteration."}
CITE = {"source":"S1","claim":"Fewer errors", "quote":"Lower errors", "relation":"context"}


def proposal(title):
    return {"title":title, "category":"intervention", "hypothesis":"Try " + title,
            "mechanism":"intermediate correction","prediction":"lower error",
            "test":"random allocation","baseline":"fixed","falsifier":"increased error",
            "limitations":"new domain","citations":[CITE]}


class ReviewCycle(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name) / "run"
        spec = prepare({"goal":"Can we reduce errors?", "sources":[DOC],
                        "limits":{"initial":1}}, provider="fixture")
        Store.create(root, spec)
        self.db = self.enterContext(Store(root))
        self.flow = Research(self.db)
        with self.db.transaction():
            self.flow.initialize()

    def answer(self, kind, **args):
        task = next(job for job in self.db.pending() if job.kind == kind)
        call = self.flow.request(task)
        ticket = self.db.claim(task, call)
        with self.db.transaction():
            reply = Reply(args, usage={"total_tokens":10})
            self.db.finish(ticket, "done", reply)
            self.flow.apply(task, args)
        return call.prompt if call else None

    def generate(self):
        self.answer("plan", objective="reduce error", criteria=["rigor"], queries=["error"],
                    boundaries="fixed budget", priorities=["replication"])
        self.answer("read", findings="uncertain", gaps=["causality"], citations=[CITE])
        prompt = self.answer("literature", **proposal("fresh"))
        self.assertIn("You are an expert tasked with formulating", prompt)
        self.assertIn("Lower errors", prompt)

    def test_rejected_screen_avoids_expensive_followups(self):
        self.generate()
        prompt = self.answer("screen", verdict="reject", reason="unsafe", query="omitted")
        self.assertNotIn(DOC["text"], prompt)
        self.assertEqual(self.db.state["ideas"]["H1"]["status"], "rejected")
        self.assertNotIn("full", [j.kind for j in self.db.pending()])

    def test_no_seed_score_before_review_and_independent_verification(self):
        self.generate()
        self.answer("screen", verdict="pass", reason="safe", query="error")
        self.answer("full", verdict="viable", novelty="uncertain", critique="limited data",
                    known=["trend"], objections=["confounding"], citations=[CITE])
        self.answer("decompose", assumptions=[{"premise":"testable", "subassumption":"observable",
                                                "critical":True}])
        self.answer("simulation", steps=["try"], failure="inconclusive", mitigation="stratify")
        self.answer("observation", analysis="neutral", conclusion="neutral", citations=[CITE])
        self.assertIsNone(self.db.state["ideas"]["H1"]["elo"])
        isolated = self.answer("verify", verdict="false", reason="counterexample", citations=[CITE])
        self.assertIn("observable", isolated)
        self.assertNotIn("Try fresh", isolated)
        self.assertEqual(self.db.state["ideas"]["H1"]["status"], "rejected")
        self.assertNotIn("admit", [j.kind for j in self.db.pending()])
