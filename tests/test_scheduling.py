"""Cost and reconsideration checks using real queue and worker handoffs."""
from test_methods import Scenario, Scripted, STUDY


class LateRecheck(Scripted):
    def reply(self, packet):
        row = super().reply(packet)
        action, data = packet["action"], packet["inputs"]
        if action == "decide":
            free = data["predecision"]["spendable"]
            if free > 3 and "observation/H000002" in data["choices"]:
                row["choice"] = "observation/H000002"
            elif "recheck/H000001" in data["choices"]:
                row["choice"] = "recheck/H000001"
        if action == "recheck":
            row.update(verdict="admit", disposition="resolved",
                       resolutions=[dict(job=k, basis="upper bound is 6") for k in data["open_issues"]])
        if action == "verify":
            row["status"] = "supports"
        return row


class SchedulingTests(Scenario):
    def test_reversing_rejection_reserves_independent_checks_and_delivery(self):
        for cap in (13, 14, 15, 24):
            with self.subTest(cap=cap):
                self.start(dict(STUDY, requirements=["independent"]), budget=cap, workers=1)
                snap = self.play(LateRecheck(verdicts={"fast": "reject"}))
                self.assertEqual(snap["status"]["status"], "complete")
                self.assertFalse(snap["status"]["pending"])
                self.assertEqual(snap["calls"][-1]["packet"]["action"], "overview")
                for choice in self.inputs(snap, "decide"):
                    advice = choice["predecision"]
                    if "recheck/H000001" in advice["costs"]:
                        self.assertEqual(advice["costs"]["recheck/H000001"], 4)
                        self.assertGreaterEqual(advice["spendable"], 4)
                    if "recheck/H000002" in advice["costs"]:
                        self.assertEqual(advice["costs"]["recheck/H000002"], 1)

    def test_repeated_abstention_returns_control_before_exhausting_the_pool(self):
        class Alternatives(Scripted):
            def reply(self, packet):
                row = super().reply(packet)
                if row.get("choice") == "batch":
                    row.update(batch=[dict(kind="generate", target="none", focus=f"alternative {i}",
                                           methods=["expansion"]) for i in range(4)])
                return row

        self.start(workers=4, budget=100)
        run = self.play(Alternatives(["batch", "finish"], votes=["abstain"] * 32))
        study = run["state"]["research"]
        self.assertEqual(len(study["ideas"]), 6)
        self.assertEqual(len(study["matches"]), 3)
        last = self.inputs(run, "decide")[-1]
        self.assertEqual(last["progress"]["paused_comparisons"], ["M0002", "M0003"])
        self.assertIn("compare", last["choices"])
        self.assertNotEqual(last["predecision"]["suggested"], "compare")
        self.assertTrue(self.inputs(run, "overview"))
        self.assertFalse(run["status"]["pending"])

    def test_all_offered_checks_include_their_mandatory_followups(self):
        class ManyQuestions(Scripted):
            def reply(self, packet):
                row = super().reply(packet)
                data = packet["inputs"]
                if packet["action"] == "review":
                    row["verdict"] = "reject"
                if packet["action"] == "decide" and not getattr(self, "chosen", None):
                    self.chosen = True
                    if "decompose/H000001" in data["choices"]:
                        row["choice"] = "decompose/H000001"
                if packet["action"] == "decompose":
                    row["questions"] = [dict(row["questions"][0], question=f"condition {i}?")
                                        for i in range(30)]
                return row

        self.start(dict(STUDY, requirements=["observation", "computed", "independent"]), budget=24)
        run = self.play(ManyQuestions())
        offered = self.inputs(run, "decide")[0]["predecision"]["costs"]
        self.assertEqual(offered["decompose/H000001"], 5)
        self.assertEqual(offered["observation/H000001"], 5)
        self.assertEqual(offered["recheck/H000001"], 6)
        for action in ("integrate", "simulation", "observation", "overview"):
            self.assertTrue(self.inputs(run, action))
        self.assertFalse(run["status"]["pending"])
        self.assertLessEqual(run["state"]["issued"], 24)

    def test_provisional_quote_is_for_one_reachable_assessment(self):
        self.start(dict(STUDY, requirements=["external"]), budget=8, workers=1)
        run = self.play(Scripted(["provisional"]))
        choice = self.inputs(run, "decide")[0]["predecision"]
        self.assertLessEqual(choice["costs"]["provisional"], choice["spendable"])
        self.assertTrue(self.inputs(run, "full"))
        self.assertTrue(self.inputs(run, "overview"))
        self.assertFalse(run["status"]["pending"])
