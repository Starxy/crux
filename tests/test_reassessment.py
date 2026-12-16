"""A rematch needs evidence and rechecks need the actual dispute."""
from test_methods import Scenario, Scripted, STUDY
from ledger import encode
from report import audit, report


class ReassessmentTests(Scenario):
    def test_cosmetic_edit_claimed_resolution_or_recycled_passage_cannot_buy_another_vote(self):
        class Editorial(Scripted):
            def reply(self, packet):
                row = super().reply(packet)
                if packet["action"] == "recheck":
                    row.update(check=check, disposition="resolved", reason="changed account", evidence=refs)
                return row

        for check, refs in [("control.", []), ("the difficulty has disappeared", []),
                            ("measured", [dict(source="s", quote="读数", support="new interpretation")])]:
            with self.subTest(check=check):
                self.start()
                run = self.play(Editorial(["recheck/H000001"], votes=["abstain", "abstain", "A", "B"]))
                last = run["samples"][-1]
                self.assertEqual(len(self.inputs(run, "vote")), 2)
                self.assertEqual(last["standings"]["coverage"]["scored_pairs"], 0)
                self.assertNotIn("compare", self.inputs(run, "decide")[-1]["choices"])

    def test_recheck_receives_both_objections_and_counterarguments_without_the_votes(self):
        class Debate(Scripted):
            def reply(self, packet):
                row = super().reply(packet)
                if packet["action"] == "vote":
                    row.update(weakness="blind-spot-" + row["vote"], change_if="paired data")
                if packet["action"] == "reply":
                    row["B"] = "unmeasured competing mechanism"
                return row

        self.start(workers=1)
        run = self.play(Debate(["recheck/H000001"], votes=["abstain", "A"]))
        task = self.inputs(run, "recheck")[0]
        self.assertIn("blind-spot-abstain", encode(task))
        cases = task["challenges"]["matches"]
        self.assertEqual([case["match"] for case in cases], ["M0001"])
        self.assertIn("blind-spot-A", encode(cases))
        self.assertIn("unmeasured competing mechanism", encode(cases))
        self.assertIn("paired data", encode(cases))
        self.assertIn("读数", encode(cases))
        for attr in ("vote", "order", "winner", "elo", "context", "job"):
            self.assertNotIn(f'"{attr}":', encode(cases))
        self.assertNotIn("challenges", encode(self.inputs(run, "vote")))

    def test_revision_cannot_keep_reusing_the_same_new_source(self):
        class Corroborate(Scripted):
            def reply(self, packet):
                row = super().reply(packet)
                if packet["action"] == "recheck":
                    row.update(disposition="resolved", check="matched phases",
                               evidence=[dict(source="calibration", quote="offset 4", support="valid")])
                return row

        self.start(dict(STUDY, sources=dict(STUDY["sources"], calibration="offset 4 at 3 Hz")))
        run = self.play(Corroborate(["recheck/H000001", "recheck/H000002"], votes=["abstain"] * 8))
        games = run["state"]["research"]["matches"]
        self.assertEqual(len(games), 2)
        self.assertEqual(games[1]["basis"]["reassessment_of"], games[0]["id"])
        self.assertIn("复核 M0001", report(run))
        self.assertEqual(self.inputs(run, "recheck")[-1]["challenges"]["matches"][0]["candidate"]["claim"],
                         "slow claims")
        self.assertNotIn("new_evidence", encode(self.inputs(run, "vote")))
        self.assertNotIn("challenges", encode(self.inputs(run, "vote")))
        games[1]["basis"]["new_evidence"][0]["source"] = "changed"
        with self.assertRaisesRegex(ValueError, "reassessment"):
            audit(run)
