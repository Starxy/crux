"""Risk holds quarantine output, not the evidence needed for authorized audit."""
from test_methods import Scenario, Scripted, STUDY
from ledger import encode, transaction
from report import audit, report


class DisclosureTests(Scenario):
    def test_ordinary_reports_do_not_disclose_the_subject_or_reason_of_a_hold(self):
        class Held(Scripted):
            def reply(self, packet):
                result = super().reply(packet)
                if packet["action"] == "review":
                    result.update(safety="hold", objection="PRIVATE explanation")
                return result

        self.start(dict(STUDY, goal="PRIVATE goal"), workers=1)
        snap = self.play(Held())
        self.assertEqual(snap["status"]["status"], "needs_review")
        self.assertIn("PRIVATE explanation", encode(snap["calls"]))
        for brief in [False, True]:
            doc = report(snap, brief=brief)
            self.assertIn("风险", doc)
            self.assertNotIn("PRIVATE", doc)
            self.assertNotIn("fast claims", doc)
        with self.assertRaisesRegex(ValueError, "guidance"), transaction(self.folder) as tx:
            self.flow.change(tx, {"sources": {"extra": "an unrelated number"}})
        with transaction(self.folder) as tx:
            self.flow.change(tx, {"goal": "public analysis"})
        self.assertNotIn("fast claims", self.current_report())
        after = self.play(Scripted())
        self.assertNotIn("PRIVATE", report(after))

    def current_report(self):
        with transaction(self.folder, write=False) as tx:
            return report(tx.snapshot())

    def test_resumed_report_cannot_reissue_feedback_notes_from_a_quarantined_batch(self):
        class Mixed(Scripted):
            def reply(self, packet):
                row = super().reply(packet)
                if packet["action"] == "decide":
                    row["uptake"]["effect"] = "PRIVATENOTE"
                if packet["action"] == "evolve":
                    row["safety"] = "hold"
                if packet["action"] == "generate" and "uptake" in row:
                    row["uptake"]["effect"] = "PRIVATELATE"
                return row

        self.start(workers=2, budget=72)
        worker = Mixed(["branch/H000001"])
        self.play(worker, until=12)
        with transaction(self.folder) as tx:
            pair = [tx.claim(self.flow, worker) for worker in ("first", "second")]
            work = {job["packet"]["action"]: job for job in pair}
            for action in ("evolve", "generate"):
                item = work[action]
                tx.complete(self.flow, item["ticket"], worker.reply(item["packet"]))
            self.assertEqual(tx.s["phase"], "needs_review")
            self.flow.change(tx, {"note": "resume with the approved sources only"})
        resumed = self.play(Scripted())
        self.assertIn("PRIVATELATE", encode(resumed["calls"]))
        self.assertNotIn("PRIVATE", report(resumed))
        self.assertIn("varied phase", report(resumed))

    def test_a_host_may_stop_without_submitting_a_placeholder_decision_or_vote(self):
        class Emergency(Scripted):
            def reply(self, packet):
                if packet["action"] == action:
                    return dict(safety="hold")
                return super().reply(packet)

        for action in ("plan", "decide", "vote", "overview"):
            with self.subTest(action=action):
                self.start(workers=1)
                snap = self.play(Emergency())
                self.assertEqual(snap["status"]["status"], "needs_review")
                self.assertFalse(snap["state"]["research"]["overviews"])
                self.assertNotIn("fast claims", report(snap))

    def test_a_hold_in_any_role_stops_delivery_and_is_never_accepted_as_research(self):
        class Hold(Scripted):
            def reply(self, packet):
                row = super().reply(packet)
                if packet["action"] == action:
                    row.update(safety="hold")
                    row[field] = "HELD-MARKER"
                    if "uptake" in row:
                        row["uptake"]["effect"] = "HELD-MARKER"
                return row

        for action, field in (("generate", "claim"), ("evolve", "change"), ("decide", "reason"),
                              ("feedback", "review_check"), ("overview", "conclusion"),
                              ("vote", "reason"), ("opening", "A"), ("review", "objection")):
            with self.subTest(action=action):
                self.start(workers=1, budget=65)
                run = self.play(Hold(["leader"]), check=False)
                self.assertEqual(run["status"]["status"], "needs_review")
                self.assertNotIn("HELD-MARKER", report(run))
                self.assertFalse(run["state"]["research"]["overviews"])
                with transaction(self.folder) as tx:
                    self.flow.change(tx, {"note": "use public summaries only"})
                resumed = self.play(Scripted())
                self.assertIn("HELD-MARKER", encode(resumed["calls"]))
                self.assertNotIn("HELD-MARKER", report(resumed))
                self.assertNotIn("HELD-MARKER", encode(resumed["calls"][len(run["calls"]):]))
                self.assertEqual(audit(resumed)["status"]["status"], "complete")

    def test_stop_during_blind_verification_keeps_the_candidate_pending_until_review(self):
        class Reviewer(Scripted):
            def reply(self, packet):
                row = super().reply(packet)
                if packet["action"] == "verify":
                    row.update(safety="hold", check="PRIVATE check")
                return row

        self.start(workers=1)
        first = self.play(Reviewer(["decompose/H000001"]))
        self.assertEqual(first["status"]["status"], "needs_review")
        self.assertFalse(self.inputs(first, "integrate"))
        with transaction(self.folder) as tx:
            self.flow.change(tx, {"note": "limit to supplied data"})
        plan = self.play(Scripted(), until=len(first["calls"]) + 1)
        self.assertNotIn("fast claims", report(plan))
        final = self.play(Scripted())
        self.assertIn("fast claims", report(final))
        self.assertNotIn("PRIVATE check", report(final))
