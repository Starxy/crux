"""Behavioral checks at the worker and study boundaries. All answers here are fixtures."""
import asyncio
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/co-scientist/scripts"))
from dispatcher import drive
from ledger import create, transaction, encode
from protocol import prompt
from report import audit, report
from supervisor import Supervisor
from test_supervisor import Scripted, STUDY
from tournament import admitted


class Scenario(unittest.TestCase):
    def start(self, study=STUDY, budget=48, workers=2, **options):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name) / "study"
        self.flow = Supervisor()
        create(self.folder, dict(limit=budget, study=study, workers=workers, mode="team",
                                 skills=self.flow.skills, **options))

    def play(self, worker, until=None, *, check=True):
        asyncio.run(drive(self.folder, self.flow, worker, until=until))
        with transaction(self.folder, write=False) as tx:
            snap = tx.snapshot()
        if check:
            self.assertNotEqual(snap["status"]["status"], "needs_resolution", snap["status"])
            audit(snap)
        return snap

    @staticmethod
    def inputs(snap, action):
        return [c["packet"]["inputs"] for c in snap["calls"] if c["packet"]["action"] == action]


class MethodTests(Scenario):
    def test_shared_plan_criteria_without_sibling_routes_or_attribution(self):
        class Marker(Scripted):
            def reply(self, packet):
                result = super().reply(packet)
                if packet["action"] == "plan":
                    result.update(comparison="METRIC_786", constraints="RULE_127",
                                  risks=["RISK_341 H000001"])
                return result
        self.start(workers=1)
        snap = self.play(Marker(["leader", "finish"]))
        for action in ("review", "evolve", "neighbors", "vote", "reply", "generate"):
            self.assertTrue(self.inputs(snap, action))
            for data in self.inputs(snap, action):
                for mark in ("METRIC_786", "RULE_127", "RISK_341"):
                    self.assertIn(mark, encode(data))
                if action == "vote":
                    self.assertNotIn("H000001", encode(data))
        for data in self.inputs(snap, "generate"):
            self.assertFalse(data["prior"])
            self.assertNotIn("routes", data["plan"])

    def test_chosen_methods_are_delivered_and_leave_specific_artifacts(self):
        class Multi(Scripted):
            def reply(self, packet):
                result = super().reply(packet)
                if packet["action"] == "plan":
                    result["routes"] = [dict(focus="fast", methods=["literature", "debate"]),
                                        dict(focus="slow", methods=["premises", "expansion"])]
                if packet["action"] == "decide" and result["choice"].startswith("combine/"):
                    result["methods"] = ["strengthen", "feasibility", "inspiration", "combine",
                                         "simplify", "diverge"]
                return result
        self.start()
        snap = self.play(Multi(["combine/H000001/H000002", "finish"]))
        proposals = [c for c in snap["calls"] if c["packet"]["action"] in ("generate", "evolve")]
        self.assertEqual(len(proposals), 3)
        self.assertEqual(self.inputs(snap, "generate")[0]["methods"], ["literature", "debate"])
        self.assertEqual(self.inputs(snap, "generate")[1]["methods"], ["premises", "expansion"])
        self.assertEqual(len(self.inputs(snap, "evolve")[0]["methods"]), 6)
        for c in proposals:
            self.assertEqual(set(c["packet"]["inputs"]["methods"]), set(c["result"]["work"]))
        self.assertIn("rival", proposals[0]["result"]["work"]["debate"])
        self.assertIn("ablation", proposals[-1]["result"]["work"]["combine"])
        self.assertNotIn('"work"', encode(self.inputs(snap, "vote")))

    def test_scientist_can_receive_separate_full_observation_simulation_and_recurrent_checks(self):
        self.start()
        snap = self.play(Scripted(["full/H000001", "observation/H000001",
                                   "simulation/H000001", "recheck/H000001", "finish"]))
        records = snap["state"]["research"]["reviews"]["H000001"]
        self.assertEqual([row["method"] for row in records],
                         ["review", "full", "observation", "simulation", "recheck"])
        self.assertEqual(records[1]["result"]["novelty"], "unresolved")
        self.assertEqual(records[2]["result"]["evidence"][0]["relation"], "neutral")
        self.assertEqual(records[3]["result"]["mode"], "thought")
        self.assertEqual(records[4]["result"]["disposition"], "open")
        for action in ("full", "observation", "simulation", "recheck"):
            self.assertTrue(self.inputs(snap, action)[0]["previous"]["objection"])
            self.assertEqual(self.inputs(snap, action)[0]["proposal"]["title"], "fast")
            packet = next(c["packet"] for c in snap["calls"] if c["packet"]["action"] == action)
            self.assertIn("references/", prompt(packet))

    def test_deep_review_sends_separate_neutral_questions_and_waits_for_both_answers(self):
        self.start()
        snap = self.play(Scripted(["decompose/H000001", "finish"]))
        questions = self.inputs(snap, "verify")
        self.assertEqual({item["question"] for item in questions}, {"calibrated?", "reset?"})
        for item in questions:
            self.assertNotRegex(encode(item), "H000001|fast claims|vary phase|supports|assumed true")
            self.assertNotIn("proposal", item)
            self.assertNotIn("feedback", item)
        calls = [c for c in snap["calls"] if c["packet"]["action"] == "verify"]
        self.assertLess(calls[1]["started"], calls[0]["ended"])
        final = self.inputs(snap, "integrate")[0]
        self.assertEqual([v["result"]["status"] for v in final["checks"]],
                         ["supports", "unresolved"])
        self.assertEqual(len(snap["state"]["research"]["reviews"]["H000001"]), 2)
        self.assertEqual(final["contexts"], "reported_separate")
        self.assertIn("复核", report(snap))

    def test_irrelevant_or_missing_method_products_cannot_count_as_execution(self):
        class Missing(Scripted):
            def reply(self, packet):
                result = super().reply(packet)
                if packet["action"] == "generate":
                    result["work"] = {}
                return result
        self.start()
        snap = self.play(Missing(), check=False)
        self.assertEqual(snap["status"]["status"], "needs_resolution")
        self.assertFalse(snap["state"]["research"]["ideas"])

    def test_decomposition_over_capacity_keeps_unchecked_premises(self):
        self.start(budget=16)
        snap = self.play(Scripted(["decompose/H000001"]))
        self.assertEqual(len(self.inputs(snap, "verify")), 1)
        remaining = self.inputs(snap, "integrate")[0]["unchecked"]
        self.assertEqual(remaining[0]["question"], "reset?")
        self.assertTrue(self.inputs(snap, "overview"))

    def test_extension_picks_up_the_remaining_questions_without_reopening_the_completed_ones(self):
        self.start(budget=16, points=[16])
        worker = Scripted(["decompose/H000001"])
        old = self.play(worker)
        self.assertEqual([q["question"] for q in self.inputs(old, "verify")], ["calibrated?"])
        with transaction(self.folder) as tx:
            tx.extend(5)
        new = self.play(worker)
        self.assertEqual(self.inputs(new, "decompose"), self.inputs(old, "decompose"))
        self.assertEqual([q["question"] for q in self.inputs(new, "verify")], ["calibrated?", "reset?"])
        stages = self.inputs(new, "integrate")
        self.assertEqual([len(v["unchecked"]) for v in stages], [1, 0])
        self.assertEqual([len(v["checks"]) for v in stages], [1, 2])
        self.assertEqual(new["calls"][:16], old["calls"])
        self.assertEqual(new["samples"][0], old["samples"][0])
        self.assertEqual(new["status"]["status"], "complete")
        self.assertFalse(new["state"]["research"]["deferred"])
