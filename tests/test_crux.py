"""Offline guards using the recorded research case. No model calls or simulated providers."""

import argparse
import copy
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CASE = ROOT / "examples" / "reviewer-bias"
sys.path.insert(0, str(ROOT / ".agents" / "skills" / "crux-co-scientist" / "scripts"))

import channels
import records
import reviewer
from contracts import Invalid, compact, digest, parse, read, validate_answer, validate_task, write


class Research(unittest.TestCase):
    def setUp(self):
        self.study = read(CASE / "study.json")

    def test_recorded_comparison_counts_once(self):
        _, eligible, _, replay = records.inspect(self.study)
        self.assertEqual(eligible, {"P3", "Q1"})
        self.assertEqual(replay["matches"], {"B1": "Q1"})
        self.assertEqual(replay["unranked"], ["P1", "P2"])
        self.assertEqual([(s["id"], s["elo"], s["games"]) for s in replay["standings"]],
                         [("Q1", 1212, 1), ("P3", 1188, 1)])

    def test_no_score_for_incomplete_or_disputed_votes(self):
        for choice, state in ((None, "pending"), ("failed", "failed"),
                              ("abstain", "abstain"), ("B", "disputed")):
            with self.subTest(state=state):
                study = copy.deepcopy(self.study)
                votes = study["matches"][0]["votes"]
                if choice:
                    votes[1]["choice"] = choice
                else:
                    votes.pop()
                replay = records.inspect(study)[3]
                self.assertEqual(replay["matches"]["B1"], state)
                self.assertFalse(replay["standings"])

    def test_reject_duplicate_match_and_reused_judge(self):
        match = self.study["matches"][0]
        self.study["matches"].append({**match, "id": "retry", "pair": match["pair"][::-1]})
        self.assertRaises(Invalid, records.inspect, self.study)
        self.study["matches"].pop()
        match["votes"][1]["session"] = match["votes"][0]["session"]
        self.assertRaises(Invalid, records.inspect, self.study)

    def test_citations_lineage_and_feedback(self):
        for section, n, key, bad in (
            ("evidence", 0, "excerpt", "missing"), ("materials", 0, "access", "metadata"),
            ("proposals", 1, "parents", ["P3"]), ("proposals", 2, "changes", []),
            ("feedback", 0, "sources", ["missing"]), ("matches", 0, "pair", ["P1", "P3"]),
        ):
            with self.subTest(section=section, key=key):
                study = copy.deepcopy(self.study)
                study[section][n][key] = bad
                self.assertRaises(Invalid, records.inspect, study)

    def test_no_transferred_approval_or_unsupported_novelty(self):
        self.study.update(matches=[], feedback=[])
        self.study["reviews"] = [r for r in self.study["reviews"] if r["id"] != "RR3"]
        self.assertEqual(records.inspect(self.study)[1], {"Q1"})
        self.study["goal"]["require_novelty"] = True
        self.assertFalse(records.inspect(self.study)[1])

    def test_revision_cannot_selectively_omit_an_objection(self):
        self.study["reviews"][0]["decision"] = "revise"
        self.assertRaisesRegex(Invalid, "missing response to .*S1", records.inspect, self.study)

    def test_blind_pair_in_both_orders(self):
        proposals, eligible, neighbors, _ = records.inspect(self.study)
        tasks = []
        with tempfile.TemporaryDirectory() as tmp:
            for i, pair in enumerate((["P3", "Q1"], ["Q1", "P3"])):
                records.check_pair(pair, eligible, neighbors)
                out = Path(tmp) / str(i)
                records.blind_pair(self.study, proposals, pair, out)
                task = validate_task(read(out / "task.json"))
                mapping = read(out / "mapping.private.json")
                self.assertEqual(mapping["task_hash"], digest(task))
                self.assertEqual(mapping["aliases"]["A"], pair[0])
                for hidden in ("P3", "Q1", "CFR1", "pair_one", "reviewer", "elo"):
                    self.assertNotIn(hidden, compact(task["candidates"]))
                self.assertRaises(FileExistsError, records.blind_pair, self.study, proposals, pair, out)
                tasks.append(task)
        self.assertEqual(tasks[0]["candidates"]["A"], tasks[1]["candidates"]["B"])
        self.assertEqual(tasks[0]["materials"], tasks[1]["materials"])


class ExternalReview(unittest.TestCase):
    def setUp(self):
        self.task = validate_task(read(CASE / "task.json"))
        self.answer = read(CASE / "answer.json")

    def test_real_cli_reply_and_tampering(self):
        self.assertEqual(validate_answer(self.task, self.answer), "partial")
        for key in ("task_id", "input_version", "assessment"):
            self.assertRaises(Invalid, validate_answer, self.task, {**self.answer, key: "wrong"})
        for key in ("locator", "material_id", "excerpt", "claim_id"):
            finding = {**self.answer["findings"][0], key: "wrong"}
            self.assertRaises(Invalid, validate_answer, self.task, {**self.answer, "findings": [finding]})

    def test_changed_answer_invalidates_ledger(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root / "budget.json", {"id": "local", "limit": 1})
            args = argparse.Namespace(to="codex", transport="cli", budget=root, timeout=120)
            plan = reviewer.prepare(args, self.task)
            attempt = root / "attempt-00000001"
            attempt.mkdir()
            write(attempt / "request.json", plan)
            write(attempt / "answer.json", self.answer)
            write(attempt / "receipt.json", {"request_hash": digest(plan), "answer_hash": digest(self.answer),
                                             "state": "completed", "verdict": self.answer["assessment"]})
            self.assertEqual(reviewer.history(root)[0]["verdict"], "partial")
            self.answer["unresolved"].clear()
            (attempt / "answer.json").write_text(compact(self.answer), encoding="utf-8")
            self.assertRaisesRegex(Invalid, "answer changed", reviewer.history, root)

    def test_scope_and_protocol(self):
        for key, value in (("scope", "online"), ("may_delegate", True), ("private", "note")):
            self.assertRaises(Invalid, validate_task, {**self.task, key: value})
        self.assertRaises(Invalid, parse, '{"id":1,"id":2}')
        self.assertRaises(Invalid, channels.command, "codex", "acp")
        self.assertEqual(channels.error_category("User location is not supported for the API use."),
                         "unsupported_location")

    def test_preview_binds_content_and_reservation_survives_interruption(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root / "budget.json", {"id": "local", "limit": 1})
            args = argparse.Namespace(to="antigravity", transport="cli", budget=root, timeout=120)
            plan = reviewer.prepare(args, self.task)
            approval = digest(plan)
            for key, value in (("target", "codex"), ("transport", "acp"), ("prompt", "changed"),
                               ("timeout_seconds", 10), ("attempt", 2)):
                self.assertRaises(Invalid, reviewer.send, root, {**plan, key: value}, approval, self.task)
            self.assertFalse(reviewer.history(root))
            (root / "attempt-00000001").mkdir()
            self.assertEqual(reviewer.history(root)[0]["state"], "unknown")
            self.assertRaises(FileExistsError, reviewer.send, root, plan, approval, self.task)
            self.assertRaisesRegex(Invalid, "exhausted", reviewer.prepare, args, self.task)
