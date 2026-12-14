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

    def check_evidence(self, verdict="consistent"):
        return self.answer("evidence_review", checks=[{"id":"C1","verdict":verdict,
                                                       "kind":"reported_fact","reason":"close reading"}])

    def test_isolated_fact_check_does_not_see_the_parent_claim_or_rating(self):
        self.generate()
        self.answer("screen", verdict="pass", reason="safe", query="error")
        self.answer("full", verdict="viable", novelty="uncertain", critique="limited",
                    known=[], objections=[], citations=[CITE])
        prompt = self.check_evidence("opposite")
        self.assertNotIn("Try fresh",prompt)
        self.assertIn("Fewer errors",prompt)
        self.assertIn(DOC["text"],prompt)
        self.assertEqual(self.db.state["ideas"]["H1"]["evidence"], "contradicted")
        self.answer("decompose",assumptions=[{"premise":"test","subassumption":"unit","critical":True}])
        self.answer("simulation",steps=["test"],failure="unknown",mitigation="control")
        self.answer("observation",analysis="new explanation",conclusion="missing piece",citations=[CITE])
        self.answer("verify",verdict="plausible",reason="testable",citations=[])
        h = self.db.state["ideas"]["H1"]
        self.assertEqual(h["status"],"rejected")
        self.assertEqual(h["positive_observations"][0]["key"],"observation:H1:0")
        self.assertIsNone(h["elo"])

    def test_no_seed_score_before_review_and_independent_verification(self):
        self.generate()
        self.answer("screen", verdict="pass", reason="safe", query="error")
        self.answer("full", verdict="viable", novelty="uncertain", critique="limited data",
                    known=["trend"], objections=["confounding"], citations=[CITE])
        self.check_evidence()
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

    def admit(self, title):
        self.answer("screen", verdict="pass", reason="safe", query="error")
        self.answer("full", verdict="viable", novelty="uncertain", critique="weak signal",
                    known=["trend"], objections=["confounding"], citations=[CITE])
        self.check_evidence()
        self.answer("decompose", assumptions=[{"premise":"testable", "subassumption":"measured",
                                                "critical":True}])
        self.answer("verify", verdict="plausible", reason="supported", citations=[CITE])
        self.answer("simulation", steps=["trial"], failure="inconclusive", mitigation="sample")
        self.answer("observation", analysis="neutral", conclusion="neutral", citations=[CITE])
        self.answer("admit")
        self.assertEqual(self.db.state["ideas"][title]["elo"], 1200)

    def test_independent_swapped_debate_and_fresh_child(self):
        from crux.tournament import start
        self.generate()
        self.admit("H1")
        with self.db.transaction():
            self.flow.issue("expert", expert="different")
        self.answer("expert", **proposal("different"))
        self.admit("H2")
        self.answer("neighbors", edges=[{"id":"H1", "score":70, "reason":"similar"}])
        state = self.db.state
        self.assertEqual(len(state["edges"]), 1)
        pair = {"pair":["H1","H2"],"mode":"pairwise","epoch":0}
        with self.db.transaction():
            start(self.flow, pair)
        self.answer("pairwise", statement="better hypothesis: 1")
        self.assertEqual(state["ideas"]["H1"]["elo"], 1212)
        with self.db.transaction():
            start(self.flow, {**pair, "mode":"ranking_debate"})
        for i in range(10):
            prompt = self.answer("ranking_debate", statement="UniquePhrase better idea: 1")
            self.assertNotIn("1212", prompt)
            if i in (0,5):
                self.assertNotIn("UniquePhrase", prompt)
            else:
                self.assertIn("UniquePhrase", prompt)
        self.assertEqual(state["matches"][-1]["status"], "disputed")
        self.assertEqual(state["ideas"]["H1"]["elo"], 1212)
        self.assertEqual(state["ideas"]["H2"]["games"], 1)
        with self.db.transaction():
            self.flow.issue("combine", parents=["H1","H2"])
        self.answer("combine", **proposal("child"))
        child = state["ideas"]["H3"]
        self.assertEqual(child["parents"], ["H1","H2"])
        self.assertEqual(child["status"], "screening")
        self.assertIsNone(child["elo"])
        self.assertEqual(child["games"], 0)
        self.assertFalse(child["body"]["citations"] == [])
        self.assertEqual(state["ideas"]["H1"]["body"]["title"],"fresh")
        self.db.verify()
