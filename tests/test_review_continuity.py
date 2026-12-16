"""Admissions, evidence and interventions observed through the research loop."""
from test_methods import Scenario, Scripted, STUDY
from ledger import encode, transaction
from report import report


class ReviewContinuity(Scenario):
    def test_a_refutation_of_unclear_scope_follows_its_exact_question_until_classified(self):
        class Scope(Scripted):
            subject = "unclear"

            def reply(self, packet):
                row = super().reply(packet)
                if packet["action"] == "decompose":
                    row["questions"] = [dict(row["questions"][0], subject=self.subject)]
                if packet["action"] == "verify":
                    row.update(status="contradicts", check="observed the reverse")
                return row

        for classification, expected in (("alternative", True), ("necessary", False)):
            with self.subTest(classification=classification):
                self.start(workers=1, budget=86)
                first = self.play(Scope(["decompose/H000001"]))
                self.assertNotIn("H000001", first["samples"][-1]["eligible"])
                with transaction(self.folder) as tx:
                    self.flow.change(tx, {"withdraw": dict(target="H000002", reason="other")})
                changed = self.play(Scripted())
                self.assertFalse(changed["samples"][-1]["eligible"])
                self.assertIn("observed the reverse", encode(self.inputs(changed, "review")[-1]))
                self.assertIn("observed the reverse", report(changed))
                with transaction(self.folder) as tx:
                    tx.extend(10)
                follow = Scope(["decompose/H000001"])
                follow.subject = classification
                final = self.play(follow)
                self.assertEqual("H000001" in final["samples"][-1]["eligible"], expected)

    def test_specialist_pass_cannot_silence_an_unresolved_objection(self):
        class Specialist(Scripted):
            def reply(self, packet):
                answer = super().reply(packet)
                if packet["action"] == "simulation":
                    answer.update(verdict="admit", check="sensor range is sufficient")
                return answer

        for verdict in ("reject", "revise"):
            with self.subTest(verdict=verdict):
                self.start(workers=1)
                snap = self.play(Specialist(["simulation/H000001"], verdicts={"fast": verdict}))
                final = snap["samples"][-1]
                self.assertEqual(final["reviews"]["H000001"][-1]["result"]["verdict"], "admit")
                self.assertEqual(final["eligible"], ["H000002"])
                self.assertFalse(self.inputs(snap, "vote"))
                self.assertIn(verdict, encode(self.inputs(snap, "overview")[-1]["blocked"]))

    def test_recheck_can_reverse_only_the_objection_it_identifies(self):
        class Reconsider(Scripted):
            def reply(self, packet):
                row = super().reply(packet)
                action, data = packet["action"], packet["inputs"]
                if action == "review" and data["proposal"]["title"] == "fast":
                    row.update(verdict="reject", objection="no matched control", issue="logic")
                if action == "simulation":
                    row.update(verdict="revise", objection="possible overflow")
                if action == "recheck":
                    issues = data.get("open_issues", {})
                    chosen = [i for i, item in issues.items() if item["objection"] == "possible overflow"]
                    row.update(disposition="resolved", reason="range checked")
                    if issues:
                        row["resolutions"] = [dict(job=j, basis="maximum 6 < limit 10") for j in chosen]
                return row

        self.start(workers=1)
        snap = self.play(Reconsider(["simulation/H000001", "recheck/H000001"]))
        blocked = encode(self.inputs(snap, "overview")[-1]["blocked"])
        self.assertIn("no matched control", blocked)
        self.assertNotIn("possible overflow", blocked)
        self.assertIn("maximum 6 &lt; limit 10", report(snap))

    def test_unrelated_change_and_fresh_sources_cannot_revive_a_refuted_version(self):
        class Counterexample(Scripted):
            def reply(self, packet):
                answer = super().reply(packet)
                if packet["action"] == "observation":
                    answer["evidence"][0].update(relation="disproved", claim="prediction above 9")
                return answer

        self.start(workers=1, budget=120)
        before = self.play(Counterexample(["observation/H000001"]))
        self.assertEqual(before["samples"][-1]["eligible"], ["H000002"])
        feedback = dict(target="H000002", reviewer="external reader", expertise="timing", conflict="none",
                        recommendation="endorse", comment="adequate", change_if="lag", evidence=[])
        for update in ({"review": feedback}, {"withdraw": dict(target="H000002", reason="unrelated")},
                       {"sources": {"new": "other measurement"}}, {"criterion": "timing only"}):
            with transaction(self.folder) as tx:
                self.flow.change(tx, update)
            after = self.play(Scripted())
            r = after["state"]["research"]
            self.assertNotIn("H000001", after["samples"][-1]["eligible"])
            self.assertFalse(any("H000001" in m["pair"] for m in r["matches"]))
            call = next(c for c in after["calls"][len(before["calls"]):] if
                        c["packet"]["action"] == "review" and
                        c["packet"]["inputs"]["proposal"]["title"] == "fast")
            self.assertIn("prediction above 9", encode(call["packet"]["inputs"]["counterevidence"]))
            self.assertIn("prediction above 9", report(after))
            self.assertEqual(after["samples"][:len(before["samples"])], before["samples"])
            before = after

    def test_cross_revision_premise_failure_follows_the_original_but_not_its_child(self):
        class Premise(Scripted):
            def reply(self, packet):
                row = super().reply(packet)
                if packet["action"] == "verify":
                    row.update(status="contradicts", check="second reading reversed")
                return row

        self.start(workers=1, budget=70)
        self.play(Premise(["decompose/H000001"]))
        with transaction(self.folder) as tx:
            self.flow.change(tx, {"note": "also check the second sensor"})
        after = self.play(Scripted(["evolve/H000001"]))
        final = after["samples"][-1]
        self.assertNotIn("H000001", final["eligible"])
        children = [k for k, v in final["ideas"].items() if v["parents"]]
        self.assertIn(children[0], final["eligible"])
        self.assertIn("second reading reversed", encode(self.inputs(after, "evolve")[0]["parent_checks"]))
        self.assertIn("second reading reversed", report(after))

    def test_a_retracted_objection_stays_closed_across_interventions(self):
        class Reversal(Scripted):
            def reply(self, packet):
                row = super().reply(packet)
                if packet["action"] == "recheck":
                    row.update(disposition="resolved", reason="incorrect range",
                               resolutions=[dict(job=j, basis="6 within [0,10]")
                                            for j in packet["inputs"]["open_issues"]])
                return row

        self.start(workers=1, budget=90)
        self.play(Scripted(verdicts={"fast": "reject"}))
        with transaction(self.folder) as tx:
            self.flow.change(tx, {"sources": {"limits": "0 to 10"}})
        snap = self.play(Reversal(["recheck/H000001"]))
        self.assertIn("H000001", snap["samples"][-1]["eligible"])
        self.assertNotIn("resolutions", encode(self.inputs(snap, "vote")))
        with transaction(self.folder) as tx:
            self.flow.change(tx, {"note": "same measurement scale"})
        last = self.play(Scripted())
        self.assertIn("H000001", last["samples"][-1]["eligible"])
        self.assertNotIn("H000001", last["state"]["research"]["prior_checks"])
