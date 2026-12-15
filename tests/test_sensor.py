"""Replay real outputs as fixtures, never contacting a provider during a test."""
import sys
import tempfile
import unittest
from pathlib import Path

SENSOR = Path(__file__).resolve().parents[1] / "examples/sensor"
sys.path.insert(0, str(SENSOR))
from replay import read, compare, metric, score
from ledger import create, transaction, encode
from report import audit
from supervisor import Supervisor
from tournament import ballot
from test_tournament import method_work


def historical_fixture(packet, recorded):
    """Adapt old shapes only for the scheduling simulation. Never alter archived data."""
    result = dict(recorded)
    if "batch" in packet["schema"]["properties"]:
        result["batch"] = []
    if "uptake" in packet["schema"]["properties"]:
        result["uptake"] = dict(disposition="deferred", reason="archive", effect="unknown")
    if packet["action"] == "plan":
        result.update(requirements=[], safety="clear", queries=[], material_limits=[])
        result["routes"] = [dict(focus=route, methods=["premises"]) for route in result["routes"]]
    if packet["action"] in ("generate", "evolve"):
        result["work"] = method_work(packet)
    if packet["action"] == "review":
        result.update(issue="other", severity="minor", safety="clear",
                      contribution=dict(kind="uncertain", source="none",
                                        reason="archive", discriminator="unknown"))
    if packet["action"] == "decide":
        result["methods"] = []
    return result


class SensorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.team = read(SENSOR / "team.json.gz")

    def test_all_predeclared_checkpoints_against_the_unseen_values(self):
        solo = read(SENSOR / "solo.json.gz")
        result = compare(self.team, solo)
        self.assertEqual(result["common_points"], [6, 10, 24])
        rows = result["scores"]
        self.assertIsNone(rows["6"]["team"]["leading_mae"])
        self.assertEqual(rows["10"]["team"]["mean_mae"], 2.5)
        self.assertAlmostEqual(rows["24"]["team"]["mean_mae"], 23/9)
        self.assertAlmostEqual(rows["24"]["team"]["leading_mae"], 4/3)
        self.assertAlmostEqual(rows["24"]["solo"]["single"]["mae"], 4/3)
        self.assertEqual(rows["24"]["solo"]["single"]["exact"], 2)
        solo["state"]["config"]["model"] = "different"
        with self.assertRaises(ValueError):
            compare(self.team, solo)

    def test_separate_extension_never_changes_the_preregistered_comparison(self):
        run = read(SENSOR / "continuation.json.gz")
        self.assertEqual(run["calls"][:24], self.team["calls"])
        self.assertEqual(run["samples"][:3], self.team["samples"])
        self.assertEqual([c["packet"]["action"] for c in run["calls"][24:]],
                         ["vote", "feedback", "overview"])
        self.assertEqual(audit(run)["revisions"][0]["matches"], 3)
        self.assertEqual(run["status"]["status"], "complete")
        primary = audit(self.team)
        self.assertEqual(primary["revisions"][0]["matches"], 2)
        self.assertTrue(primary["all_successes_distinct_codex"])
        self.assertGreater(primary["feedback_dispatches"]["evolution"], 0)
        self.assertEqual(primary["peak_inflight"], 2)
        self.assertLess(self.team["calls"][3]["started"], self.team["calls"][1]["ended"])

    def test_isolated_revote_matches_new_exhibits_and_preserves_original_record(self):
        r = self.team["state"]["research"]
        old = self.team["calls"][8]["packet"]["inputs"]["exhibits"]
        self.assertIn("研究者原案", encode(old))
        votes = read(SENSOR / "revote.json.gz")
        for reverse, call in enumerate(votes):
            new = ballot(r, r["matches"][0], bool(reverse))
            self.assertEqual(new, call["packet"]["inputs"]["exhibits"])
            self.assertNotRegex(encode(new), r"候选\s*\d+|原案|H\d{6}")
        self.assertEqual(len({v["receipt"]["context"] for v in votes}), 2)
        self.assertEqual([v["result"]["vote"] for v in votes], ["B", "A"])

    def test_avoid_budget_overrun_when_replaying_the_actual_decision_point(self):
        # Simulate the same choices and arrival order under today's contracts.
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "replay"
            flow = Supervisor()
            # Keep the two historical checkpoints under the full 24-call allowance.
            # A new study with a hard stop at ten must now reserve a synthesis.
            create(work, dict(self.team["state"]["config"], limit=24, points=[6, 10, 24]))
            tickets, packets = {}, {}
            for event in self.team["events"]:
                data = event["data"]
                if event["kind"] not in {"dispatch", "result"}:
                    continue
                i = data["call"]
                old = self.team["calls"][i - 1]
                with transaction(work) as tx:
                    if event["kind"] == "dispatch":
                        item = tx.claim(flow, "archived-output")
                        self.assertEqual(item["job"], old["job"])
                        if i == 21:
                            inputs = item["packet"]["inputs"]
                            self.assertEqual(inputs["remaining_after_this_call"], 3)
                            self.assertNotIn("compare", inputs["choices"])
                            self.assertIn("compare", old["packet"]["inputs"]["choices"])
                            break
                        tickets[i], packets[i] = item["ticket"], item["packet"]
                    else:
                        tx.complete(flow, tickets[i], historical_fixture(packets[i], old["result"]))
            self.assertEqual(len(tickets), 20)

    def test_old_plan_already_mentioned_the_six_child_forecasts(self):
        evidence = audit(self.team)["revisions"][0]["contributions"]["H000003"]
        self.assertIn("plan/3", evidence["forecast_overlap"])
        self.assertNotEqual(evidence["kind"], "new_mechanism")

    def test_unusable_predictions_are_not_treated_as_successful_or_silently_dropped(self):
        truth = {"x": 3}
        self.assertIsNone(metric(None, truth))
        self.assertIsNone(metric(dict(forecasts=[dict(case_id="x", value="nan")]), truth))
        sample = dict(eligible=["A", "B"], ideas={
            "A": dict(proposal=dict(forecasts=[dict(case_id="x", value="3")])),
            "B": dict(proposal=dict(forecasts=[]))})
        self.assertIsNone(score(sample, truth)["mean_mae"])
