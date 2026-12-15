"""Regression tests for contradictory evidence, durable provenance and blind ballots."""
from copy import deepcopy

from test_methods import Scenario
from test_supervisor import Scripted, STUDY
from ledger import transaction, encode
from report import audit, report
from tournament import admitted


class IntegrityTests(Scenario):
    def test_a_more_favorable_check_cannot_silently_erase_a_counterexample(self):
        class Changed(Scripted):
            checks = 0

            def reply(self, packet):
                answer = super().reply(packet)
                if packet["action"] == "verify":
                    self.checks += 1
                    answer["status"] = "contradicts" if self.checks <= 4 else "supports"
                return answer

        self.start(dict(STUDY, requirements=["independent"]))
        run = self.play(Changed(["decompose/H000001", "finish"]))
        self.assertEqual(len(run["state"]["research"]["investigations"]), 3)
        self.assertFalse(admitted(run["state"]["research"])[0])
        self.assertIn("反证", encode(run["samples"][-1]["blocked"]["H000001"]))

    def test_posthoc_edits_to_the_provenance_or_debate_are_detected(self):
        self.start()
        run = self.play(Scripted(["leader", "finish"]))
        for mutate in (
            lambda r: r["plan"].update(question="forged question"),
            lambda r: r["decisions"][0].update(focus="replaced"),
            lambda r: r["matches"][0]["opening"].update(A="replaced"),
            lambda r: r["edges"][0].update(score=1),
            lambda r: r["origins"]["H000003"].update(first="child1 mechanism"),
            lambda r: r["ideas"]["H000003"].update(parents=[]),
        ):
            copy = deepcopy(run)
            mutate(copy["state"]["research"])
            with self.subTest(mutate=mutate), self.assertRaises(ValueError):
                audit(copy)

    def test_an_edited_on_disk_queue_is_detected_before_a_new_claim(self):
        import sqlite3
        from contextlib import closing
        self.start()
        self.play(Scripted(), until=2)
        with closing(sqlite3.connect(self.folder / "research.sqlite3")) as db, db:
            db.execute("UPDATE jobs SET name='tampered' WHERE id=(SELECT MAX(id) FROM jobs)")
        with self.assertRaisesRegex(ValueError, "ledger"):
            with transaction(self.folder) as tx:
                tx.claim(self.flow, "next")


    def test_judges_read_objections_and_quotes_but_not_review_labels_or_reviewer_names(self):
        class Named(Scripted):
            def reply(self, packet):
                answer = super().reply(packet)
                if packet["action"] == "review" and packet["inputs"]["scientist_reviews"]:
                    answer.update(check="reviewer-seven verified the phase shift", objection="sampling lag")
                return answer
        self.start(budget=42)
        self.play(Scripted())
        row = dict(target="H000001", reviewer="reviewer-seven", expertise="timing",
                   conflict="none", recommendation="revise", comment="check lag",
                   change_if="matched", evidence=[])
        with transaction(self.folder) as tx:
            self.flow.change(tx, {"review": row})
        snap = self.play(Named())
        judge = self.inputs(snap, "vote")[-1]
        self.assertIn("sampling lag", encode(judge))
        self.assertIn("phase shift", encode(judge))
        self.assertNotIn("reviewer-seven", encode(judge))
        for exhibit in judge["exhibits"].values():
            for field in ("verdict", "severity", "contribution", "disposition", "safety", "issue"):
                self.assertNotIn(field, exhibit["review"])

    def test_both_ballots_keep_earlier_objections_and_checked_passages_without_past_votes(self):
        class Layered(Scripted):
            def reply(self, packet):
                result = super().reply(packet)
                if packet["action"] == "review":
                    result["objection"] = "narrow range H000002"
                if packet["action"] == "full":
                    result.update(evidence=[dict(source="s", quote="读数为 6", support="documented event",
                                                 claim="one reading", subject="necessary", stance="supports")])
                return result

        self.start(dict(STUDY, requirements=["sources", "observation"]))
        run = self.play(Layered(["recheck/H000001"]))
        ab, ba = [data["exhibits"] for data in self.inputs(run, "vote")[:2]]
        self.assertEqual(ab, {"A": ba["B"], "B": ba["A"]})
        for side in ab.values():
            self.assertIn("narrow range", encode(side))
            self.assertIn("documented event", encode(side))
            self.assertNotIn("H000002", encode(side))
            for key in ("contribution", "verdict", "severity", "novelty", "uptake", "safety"):
                self.assertNotIn(f'"{key}":', encode(side))
        from tournament import ballot
        r = run["state"]["research"]
        self.assertEqual(r["reviews"]["H000001"][-1]["method"], "recheck")
        self.assertEqual(ballot(r, r["matches"][0], False), ab)

    def test_empty_feedback_is_identified_without_echoing_answer_content(self):
        class Blank(Scripted):
            def reply(self, packet):
                result = super().reply(packet)
                if packet["action"] == "feedback":
                    result.update(pattern="", exception="unrelated private answer text")
                return result

        self.start()
        run = self.play(Blank(), check=False)
        self.assertEqual(run["status"]["status"], "needs_resolution")
        error = run["calls"][-1]
        self.assertEqual(error["packet"]["action"], "feedback")
        self.assertIn("output.pattern", error["error"])
        self.assertIn("output.pattern", encode(run["status"]["pending"]))
        self.assertNotIn("unrelated private", encode(run["status"]["pending"]))
        self.assertIn("output.pattern", report(run))
        self.assertEqual(error["packet"]["schema"]["properties"]["pattern"]["minLength"], 1)
        with transaction(self.folder) as tx:
            tx.retry(error["job"], "confirmed the previous computation is complete")
        done = self.play(Scripted())
        self.assertEqual(done["calls"][:len(run["calls"])], run["calls"])
        self.assertEqual(audit(done)["attempts"]["failed"], 1)
        self.assertEqual(done["status"]["status"], "complete")

    def test_uncertain_cli_receipts_remain_counted_without_silent_retries_or_raw_diagnostics(self):
        from codex_worker import parse_events

        class Interrupted:
            name = "codex"

            async def complete(self, packet):
                events = [dict(type="thread.started", thread_id="private"), dict(type="turn.started"),
                          dict(type="item.completed", item=dict(type="web_search", result="private")),
                          dict(type="item.completed", item=dict(type="error", message="private")),
                          dict(type="turn.failed", error=dict(message="private"),
                               usage=dict(input_tokens=10, output_tokens=2))]
                return parse_events("\n".join(map(encode, events)).encode())

        self.start()
        run = self.play(Interrupted(), check=False)
        self.assertEqual(len(run["calls"]), 1)
        self.assertEqual(run["status"]["status"], "needs_resolution")
        self.assertEqual(run["status"]["usage"]["reported_tokens"], 12)
        self.assertEqual(run["status"]["usage"]["unmetered"], 0)
        self.assertIsNone(run["calls"][0]["result"])
        self.assertEqual(audit(run)["tools"]["web_search"], 1)
        self.assertEqual(audit(run)["successful_codex_contexts"], 0)
        self.assertIn("Codex task error", report(run, brief=True))
        self.assertIn("部分回执", report(run))
        self.assertNotIn("private", encode(run))
        run["calls"][0]["error"] = "another error"
        with self.assertRaisesRegex(ValueError, "settlement"):
            audit(run)
