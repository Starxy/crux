"""Simulated model decisions. No live CLI, credentials or network required."""
import asyncio
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/co-scientist/scripts"))
from dispatcher import drive
from ledger import create, transaction, digest
from supervisor import Supervisor, Single, check_study
from report import audit, report
from test_tournament import Fixture, STUDY, idea


class Scripted(Fixture):
    def __init__(self, decisions=(), **kw):
        super().__init__(**kw)
        self.actions = iter(decisions)

    def draft(self, packet):
        action, data = packet["action"], packet["inputs"]
        if action == "decide":
            default = "provisional" if "provisional" in data["choices"] else "finish"
            choice = next(self.actions, default)
            if choice == "leader":
                choice = "evolve/" + data["progress"]["leaders"][0]
            return dict(choice=choice, reason="addresses assumptions", focus="measure at 2 Hz", methods=[])
        if action == "feedback":
            return dict(pattern="confounding", exception="steady", review_check="vary phase",
                        explore="test inverse relation")
        if action == "overview":
            return dict(conclusion="limited", evidence=[], disagreements="lag", limitations="one sensor",
                        next_test="alternate", change_if="delayed",
                        experts=[dict(specialty="计量", person="none", source="none",
                                      question="phase?", conflict_check="conflicting affiliations")])
        if action == "single":
            return dict(idea(f"round {data['round']}"), notebook=f"iteration {data['round']}")
        return super().draft(packet)


class StudyTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.folder = Path(work.name) / "study"
        self.flow = Supervisor()
        self.worker = Scripted(["leader", "recheck/H000001", "expand", "compare"])

    def make(self, limit=60, points=None):
        create(self.folder, dict(limit=limit, workers=2, points=points or [], study=STUDY))

    def run_until(self, until=None):
        result = asyncio.run(drive(self.folder, self.flow, self.worker, until=until))
        with transaction(self.folder, write=False) as tx:
            snap = tx.snapshot()
        self.assertNotEqual(result["status"], "needs_resolution", result)
        return snap

    def test_feedback_reaches_all_three_roles_and_alters_later_dispatch(self):
        self.make()
        snap = self.run_until()
        state = snap["state"]
        self.assertEqual(state["phase"], "complete")
        r = state["research"]
        self.assertGreaterEqual(len(state["feedback"]), 2)
        self.assertEqual(len(r["reviews"]["H000001"]), 2)
        self.assertGreaterEqual(len(r["matches"]), 3)
        roles = set()
        for call in snap["calls"]:
            packet = call["packet"]
            version = packet["feedback_version"]
            if packet["role"] == "ranking":
                self.assertNotIn("feedback", packet["inputs"])
            if version:
                self.assertEqual(packet["inputs"]["feedback"], state["feedback"][version - 1]["result"])
                roles.add(packet["role"])
        self.assertTrue({"generation", "evolution", "reflection"}.issubset(roles))
        first = next(c for c in snap["calls"] if c["packet"]["action"] == "feedback")
        self.assertIn("reply", first["packet"]["inputs"]["matches"][0])
        dispatch = [e["data"]["policy"] for e in snap["events"] if e["kind"] == "dispatch"]
        self.assertGreater(len({digest(d["weights"]) for d in dispatch}), 2)
        self.assertTrue(any(d["active"] for d in dispatch))
        self.assertEqual(r["overviews"][0]["result"]["conclusion"], "limited")

    def test_branch_runs_parallel_generation_and_evolution_from_feedback(self):
        self.make()
        self.worker = Scripted(["branch/H000001", "finish"])
        snap = self.run_until()
        calls = snap["calls"]
        pair = calls[12:14]
        self.assertEqual({c["packet"]["action"] for c in pair}, {"generate", "evolve"})
        self.assertTrue(all(c["packet"]["feedback_version"] == 1 for c in pair))
        self.assertLess(pair[1]["started"], pair[0]["ended"])
        self.assertEqual(len(snap["state"]["research"]["ideas"]), 4)
        self.assertEqual(audit(snap)["peak_inflight"], 2)

    def test_detect_modified_packet_vote_or_checkpoint_and_keep_research_limits_visible(self):
        self.make(12, [6, 10])
        snap = self.run_until(10)
        self.assertEqual(audit(snap)["revisions"][0]["matches"], 1)
        self.assertIn("未完成任务", report(snap))
        self.assertIn("推翻条件", report(snap))
        snap["calls"][1]["packet"]["inputs"]["route"] += " tampered"
        with self.assertRaisesRegex(ValueError, "dispatch mismatch"):
            audit(snap)
        snap = self.run_until(10)
        snap["state"]["research"]["matches"][0]["votes"]["ba"]["result"]["vote"] = "abstain"
        with self.assertRaisesRegex(ValueError, "vote mismatch"):
            audit(snap)
        snap = self.run_until(10)
        snap["samples"][0]["usage"]["calls"] += 1
        with self.assertRaisesRegex(ValueError, "checkpoint"):
            audit(snap)

    def test_more_compute_continues_same_job_history_and_frozen_samples(self):
        self.make(12, [6, 10])
        first = self.run_until(10)
        self.assertEqual(first["status"]["status"], "running")
        with transaction(self.folder) as tx:
            with self.assertRaisesRegex(ValueError, "future"):
                tx.extend(10, [8])
            tx.extend(8, [13, 20])
        more = self.run_until()
        self.assertEqual(first["samples"], more["samples"][:2])
        self.assertEqual([p["usage"]["calls"] for p in more["samples"]], [6, 10, 13, 20])
        self.assertEqual(first["calls"], more["calls"][:10])
        self.assertEqual([len(p["ideas"]) for p in more["samples"]], [2, 2, 3, 3])
        self.assertEqual(more["samples"][-1]["standings"]["coverage"]["scored_pairs"], 2)

    def test_do_not_start_an_optional_debate_that_cannot_collect_both_ballots(self):
        self.make(24, [6, 10, 24])
        self.worker = Scripted(["leader", "finish"])
        snap = self.run_until()
        last = [c for c in snap["calls"] if c["packet"]["action"] == "decide"][-1]
        self.assertTrue(last["packet"]["inputs"]["next_pair"]["debate"])
        self.assertEqual(last["packet"]["inputs"]["remaining_after_this_call"], 3)
        self.assertNotIn("compare", last["packet"]["inputs"]["choices"])
        self.assertEqual(snap["status"]["status"], "complete")
        self.assertEqual(snap["status"]["pending"], [])

    def test_restart_from_overview_allows_a_further_decision(self):
        self.make()
        self.worker = Scripted(["finish", "leader", "finish"])
        old = self.run_until()
        self.assertEqual(old["status"]["status"], "complete")
        self.assertEqual(old["samples"][-1]["usage"]["calls"], len(old["calls"]))
        with transaction(self.folder) as tx:
            tx.extend(8)
        now = self.run_until()
        self.assertEqual(len(now["state"]["research"]["overviews"]), 2)
        self.assertEqual(now["calls"][:len(old["calls"])], old["calls"])
        self.assertEqual(len(now["state"]["research"]["ideas"]), 3)

    def test_revise_while_two_workers_are_live_drains_then_archives_old_results(self):
        self.make()
        self.run_until(8)
        with transaction(self.folder) as tx:
            left, right = tx.claim(self.flow, "a"), tx.claim(self.flow, "b")
            self.flow.change(tx, {"criterion": "反例", "note": "请区分延迟",
                                  "sources": {"new": "现在读数为 7"}})
            tx.complete(self.flow, left["ticket"], self.worker.reply(left["packet"]))
            self.assertIsNone(tx.claim(self.flow, "c"))
            self.assertEqual(tx.s["revision"], 1)
        with transaction(self.folder) as tx:
            tx.complete(self.flow, right["ticket"], self.worker.reply(right["packet"]))
            self.assertEqual(tx.s["revision"], 2)
            self.assertEqual(len(tx.s["history"][0]["research"]["matches"]), 1)
            self.assertEqual(tx.s["research"]["matches"], [])
            self.assertEqual(tx.s["research"]["reviews"], {})
            self.assertTrue(all(j["revision"] == 2 for j in tx.jobs("ready")))
        snap = self.run_until(15)
        calls = snap["calls"][10:]
        self.assertIn("new", calls[0]["packet"]["inputs"]["study"]["sources"])
        self.assertTrue(all(c["packet"]["feedback_version"] == 0 for c in calls))
        self.assertGreaterEqual(sum(c["packet"]["action"] == "review" for c in calls), 2)

    def test_pending_stale_feedback_is_retired_when_new_evidence_arrives(self):
        self.make()
        self.run_until(10)
        with transaction(self.folder) as tx:
            self.flow.change(tx, {"sources": {"s2": "counterexample"}})
            self.assertEqual([j["action"] for j in tx.jobs("superseded")], ["feedback"])
            self.assertEqual(tx.s["revision"], 2)

    def test_combined_update_cannot_add_the_new_proposal_to_the_old_epoch(self):
        self.make()
        self.run_until(10)
        with transaction(self.folder) as tx:
            with self.assertRaisesRegex(ValueError, "nothing"):
                self.flow.change(tx, {"goal": STUDY["goal"]})
            self.flow.change(tx, {"note": "new direction", "candidate": idea("late")})
            self.assertEqual(len(tx.s["history"][0]["research"]["ideas"]), 2)
            self.assertEqual(len(tx.s["research"]["ideas"]), 3)

    def test_add_scientist_proposal_without_invalidating_prior_comparisons(self):
        self.make()
        first = self.run_until(10)
        with transaction(self.folder) as tx:
            self.flow.change(tx, {"candidate": idea("from scientist")})
        after = self.run_until(17)
        a, b = first["state"]["research"], after["state"]["research"]
        self.assertEqual(a["matches"][0], b["matches"][0])
        self.assertEqual(after["state"]["revision"], 1)
        self.assertIn("H000003", b["reviews"])
        self.assertEqual(b["ideas"]["H000003"]["route"], "scientist")

    def test_no_leader_after_dispute_and_new_route_is_a_real_choice(self):
        self.make()
        self.worker = Scripted(["expand", "finish"], votes=["A", "A"])
        snap = self.run_until()
        decision = next(c for c in snap["calls"] if c["packet"]["action"] == "decide")
        self.assertFalse(decision["packet"]["inputs"]["progress"]["leaders"])
        self.assertEqual(decision["packet"]["inputs"]["progress"]["unsettled"], 1)
        self.assertEqual(len(snap["state"]["research"]["ideas"]), 3)

    def test_cannot_forge_references_or_execute_unsupported_model_decisions(self):
        self.make()
        self.run_until(10)
        for update in ({"sources": {"s": "replacement"}}, {"goal": ""}, {"shell": "anything"},
                       {"candidate": dict(idea("x"), forecasts=[])}):
            with self.assertRaises(ValueError), transaction(self.folder) as tx:
                self.flow.change(tx, update)
        self.worker = Scripted(["evolve/H999999"])
        result = asyncio.run(drive(self.folder, self.flow, self.worker))
        self.assertEqual(result["status"], "needs_resolution")
        self.assertEqual(result["pending"][0]["name"], "decide/11")
        self.assertEqual(result["usage"]["calls"], 12)

    def test_no_admission_is_an_explicit_inconclusive_result(self):
        self.make()
        self.worker = Scripted(verdicts={"slow": "reject", "fast": "reject"})
        run = self.run_until()
        self.assertEqual(run["status"]["status"], "insufficient")
        self.assertFalse(run["state"]["research"]["matches"])

    def test_a_single_author_has_no_peers_and_gets_every_prior_note(self):
        self.flow = Single()
        create(self.folder, dict(limit=4, points=[1, 4], workers=1, study=STUDY))
        run = self.run_until()
        last = run["calls"][-1]
        self.assertEqual(last["packet"]["inputs"]["previous"]["title"], "round 3")
        self.assertEqual(last["packet"]["inputs"]["earlier_notes"], ["iteration 1", "iteration 2"])
        self.assertTrue(all(c["packet"]["role"] == "baseline" for c in run["calls"]))
        self.assertEqual(run["samples"][0]["answer"]["title"], "round 1")
        self.assertEqual(run["samples"][-1]["rounds"], 4)
        self.assertNotIn("research", run["state"])

    def test_invalid_study_fails_before_dispatch(self):
        check_study(STUDY)
        for bad in (dict(STUDY, cases=[]), dict(STUDY, sources={"bad": None}),
                    dict(STUDY, criterion="  "), dict(STUDY, truth={"q": "answer"})):
            with self.assertRaises(ValueError):
                check_study(bad)
