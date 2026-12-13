import subprocess
import unittest
from collections import Counter
from unittest.mock import patch

from crux.experiments import trials
from crux.experiments.feedback import feedback
from crux.experiments.pipeline import classify, run
from crux.files import encode, parse_json, read_json
from tests.cpu import CpuFixture, in_process
from tests.test_skills import invoke


class ScreeningTests(CpuFixture, unittest.TestCase):
    def baseline(self):
        case = self.case()
        auth = case.authorize(None, True)
        run(case, "baseline", auth)
        return case, auth

    def test_matched_screen_full_batch_and_feedback(self):
        case, auth = self.baseline()
        screen = run(case, "screen", auth)
        result = screen.results["screen"]
        self.assertEqual(result["selected_k"], 1)
        self.assertEqual(result["control_k"], 3)
        self.assertEqual(result["locked"], [["x", 3], ["xz", 1], ["x", 1]])
        by_method = Counter((r["space"], r["k"]) for rows in screen.trials.values() for r in rows)
        self.assertEqual(len(by_method), 6)
        self.assertEqual(set(by_method.values()), {2})
        self.assertFalse((case.path / "final").exists())
        final = run(case, "final", auth)
        self.assertEqual(final.results["final"]["candidate_mae"], [1, 1])
        self.assertEqual(final.results["final"]["vs_control"], [14, 14])
        self.assertEqual(len(final.trials["final"]), 6)
        for trial in final.trials["final"]:
            self.assertEqual(trial["target_ids"], case.split.test)
            self.assertEqual(trial["train_ids"], case.split.train + case.split.validation)
        out = self.root/"next.md"
        with patch.object(trials, "capture", side_effect=AssertionError):
            with self.assertRaisesRegex(ValueError, "completed"):
                run(case, "final", auth)
            self.assertEqual(run(case, "verify").results, final.results)
            invoke("experiment", "verify", *self.args, "--result-sha256", screen.previous, expected=2)
            invoke("experiment", "feedback", *self.args, out, "--result-sha256", final.previous)
            invoke("experiment", "feedback", *self.args, out, expected=2)
        text = out.read_text("utf8")
        self.assertIn("promoted", text)
        self.assertNotIn("candidate_mae", text)
        self.assertNotIn("MAE", text.split("## final")[1])
        self.assertIn(case.identity, text)
        req = parse_json(invoke("skills", "review", self.demo/"research-goal.md", "--context", out))
        self.assertIn(case.identity, req["request"]["data"]["question"]["scope"][0])

    def test_baseline_failure_stops_advancement_and_retesting(self):
        self.rules.write_bytes(encode(dict(read_json(self.rules), expected_mae=[15, 16])))
        self.refreeze("mismatch")
        case = self.case()
        auth = case.authorize(self.simulated_approval(case), False)
        session = run(case, "baseline", auth)
        self.assertEqual(session.results["baseline"]["outcome"], "baseline_mismatch")
        with self.assertRaisesRegex(ValueError, "does not permit"):
            run(case, "screen", auth)
        self.assertFalse((case.path/"screen.claim.json").exists())
        self.assertIn("baseline_mismatch", feedback(run(case, "verify")))

    @in_process
    def test_no_clear_gain_keeps_final_data_closed(self):
        self.assertEqual(classify([-1, 0], 1), "refuted")
        self.assertEqual(classify([1, 0], 1), "insufficient_evidence")
        self.assertEqual(classify([1, 1], 1), "observed_gain")
        self.rules.write_bytes(encode(dict(read_json(self.rules), min_gain=16)))
        self.refreeze("strict")
        case = self.case()
        auth = case.authorize(self.simulated_approval(case), False)
        run(case, "baseline", auth)
        session = run(case, "screen", auth)
        self.assertEqual(session.results["screen"]["outcome"], "insufficient_evidence")
        self.assertFalse(session.results["screen"]["locked"])
        with self.assertRaisesRegex(ValueError, "does not permit"):
            run(case, "final", auth)
        self.assertFalse((case.path/"final.claim.json").exists())

    def test_failed_attempt_withholds_selection_and_keeps_details(self):
        case, auth = self.baseline()
        with patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("worker", 1)):
            session = run(case, "screen", auth)
        self.assertEqual(session.results["screen"]["outcome"], "execution_failed")
        self.assertEqual(session.results["screen"]["methods"][0]["decision"], "repair_required")
        self.assertIn("timeout", feedback(session))
        self.assertEqual(run(case, "verify").results, session.results)
        with self.assertRaisesRegex(ValueError, "does not permit"):
            run(case, "final", auth)

    @in_process
    def test_reserved_final_batch_is_not_repeated_after_interruption(self):
        case, auth = self.baseline()
        run(case, "screen", auth)
        with patch.object(trials, "capture", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                run(case, "final", auth)
        self.assertTrue((case.path/"final.claim.json").is_file())
        with self.assertRaises(FileExistsError):
            run(case, "final", auth)
        with self.assertRaisesRegex(ValueError, "incomplete"):
            run(case, "verify")

    @in_process
    def test_new_lock_cannot_reopen_same_final_data_in_project(self):
        case, auth = self.baseline()
        run(case, "screen", auth)
        run(case, "final", auth)
        self.plan.write_bytes(encode(dict(read_json(self.plan), id="new")))
        self.refreeze("duplicate-data")
        second = self.case()
        approved = second.authorize(self.simulated_approval(second), False)
        run(second, "baseline", approved)
        run(second, "screen", approved)
        with patch.object(trials, "capture", side_effect=AssertionError):
            with self.assertRaises(FileExistsError):
                run(second, "final", approved)
        self.assertFalse((second.path / "final").exists())
