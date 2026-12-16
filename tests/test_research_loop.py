"""Independent arithmetic for the synthetic paired update and calibration trial."""
import json
import runpy
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1] / "examples" / "research-loop"
CHECK = runpy.run_path(str(ROOT / "replay.py"))


class ResearchLoopExamples(unittest.TestCase):
    def test_transcript_json_keeps_mathematical_signs_on_non_utf8_terminals(self):
        import os
        import subprocess
        import sys
        result = subprocess.run([sys.executable, "-S", "-B", str(ROOT / "transcript.py")],
                                env={**os.environ, "PYTHONIOENCODING": "gbk"}, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("−", result.stdout.decode("utf-8"))
        self.assertTrue(json.loads(result.stdout))

    def test_pairing_fits_all_margins_but_equal_overall_hides_opposite_effects(self):
        answer = CHECK["evaluate"]()
        first, paired = answer["initial"], answer["paired"]
        self.assertEqual(first["overall_pct"], [74, 36])
        self.assertEqual(first["equal_weights_pct"], [50, 60])
        self.assertEqual(first["possible_paired_change_pp"], [-69, 31])
        self.assertEqual(paired["total"], dict(n=200, hits=[114, 114], discordant=[14, 14], change_pp=0))
        self.assertEqual([paired[k]["change_pp"] for k in ("短", "长")], [5, -5])

    def test_misaligned_follow_up_is_rejected_before_interpreting_it(self):
        rows, _ = CHECK["initial"]((ROOT / "汇总.md").read_text(encoding="utf-8-sig"))
        data = json.loads((ROOT / "update.json").read_text(encoding="utf-8"))["sources"]["补充配对表"]
        for wrong in [data.replace("69,3", "68,3"), data.replace("仅直接命中", "仅拆分命中"),
                      data + "\n" + data.splitlines()[-1]]:
            with self.assertRaises(ValueError):
                CHECK["paired"](rows, wrong)

    def test_exact_fit_and_noise_bound_have_separate_answers(self):
        result = CHECK["evaluate"]()["calibration"]
        self.assertEqual([result["slope"], result["intercept"], result["check_residual"]], ["1", "3", "0"])
        self.assertEqual(result["min_common_error_for_pure_gain"], "21/11")
        self.assertEqual(result["example_gain"], "17/11")
        self.assertEqual(len(set(result["exact_ratios"])), 3)

    def test_calibration_checks_use_the_original_directions_and_count_sources_once(self):
        import hashlib
        from collections import Counter
        data = json.loads((ROOT / "calibration-result.json").read_text(encoding="utf-8"))
        passages = data["passages"]
        self.assertEqual(Counter(row["match"] for row in passages),
                         Counter(exact=2, inline_math=1, passage=1))
        self.assertEqual(len({row["origin"] for row in passages}), 2)
        lines = (ROOT / "读数.md").read_text(encoding="utf-8").splitlines()[3:5]

        def fingerprint(text):
            return hashlib.sha256(json.dumps(text, ensure_ascii=False).encode("utf-8")).hexdigest()

        self.assertEqual({row["sha256"] for row in passages if row["kind"] == "file"},
                         {fingerprint(line) for line in lines})
        self.assertEqual(len(data["calls"]), 42)
        self.assertEqual([row["id"] for row in data["calls"]], list(range(1, 43)))
        self.assertEqual(sum(row["tokens"] for row in data["calls"]), 9348347)
        found = set()
        for key, outcome in data["candidates"].items():
            self.assertEqual(len(outcome["reviews"]), 4)
            self.assertEqual(set(outcome["reviews"].values()), {"revise"})
            needed = [c for c in outcome["checks"] if c["subject"] == "necessary"]
            self.assertEqual(sum(c["actual"] == "unresolved" for c in needed), 5)
            self.assertEqual(sum(c["actual"] == c["expected"] for c in needed),
                             {"H000001": 5, "H000002": 7}[key])
            self.assertLessEqual(len(outcome["checks"]), outcome["capacity"])
            for check in outcome["checks"]:
                found.add(check["call"])
        self.assertEqual(found, {row["id"] for row in data["calls"] if row["action"] == "verify"})
        self.assertEqual(len(found), 24)
        self.assertEqual(data["eligible"], [])


class InstalledRequestTests(unittest.TestCase):
    def test_preferred_pulse_maximizes_distance_between_allowable_intervals(self):
        from fractions import Fraction
        import subprocess
        import sys
        folder = ROOT / "pulse"
        result = json.loads((folder / "result.json").read_text(encoding="utf-8"))
        self.assertEqual(result["attempts"], {"done": 10, "unknown": 1})
        self.assertEqual(result["scored_pairs"], 0)
        self.assertEqual(result["host"]["completed"], 10)
        gaps = {}
        for k in range(4):
            x = ["12" if i == k else "0" for i in range(4)]
            output = subprocess.check_output([sys.executable, "-I", "-S", "-B", "meter.py", *x],
                                             cwd=folder, timeout=10)
            row = json.loads(output)["rows"][-1]
            window, lag = 6 * int(k >= 2), Fraction(12, 2 ** (4 - k))
            self.assertEqual((row["window"], row["lag"]), (window, lag))
            gaps[tuple(x)] = max(0, abs(window - lag) - 2 * Fraction(3, 5))
        self.assertEqual(list(map(float, gaps.values())), [0, 0.3, 1.8, 0])
        self.assertEqual(max(gaps, key=gaps.get), ("0", "0", "12", "0"))
        self.assertIn("0 → 0 → 12 → 0", result["conclusion"])
        for interval in ("[2.4,3.6]", "[5.4,6.6]"):
            self.assertIn(interval, result["change_if"])


class TranscriptTests(unittest.TestCase):
    def test_live_intervention_is_not_retroactive_and_keeps_the_rejected_result(self):
        import gzip
        module = runpy.run_path(str(ROOT / "transcript.py"))
        trace = module["decode"](gzip.decompress((ROOT / "retrieval.json.gz").read_bytes()))
        old, new = module["check"](trace)
        self.assertEqual(old["calls"], 23)
        self.assertEqual(old["eligible"], ["H000001", "H000002", "H000003"])
        self.assertEqual(new["failed"], [54])
        self.assertEqual(new["eligible"], ["H000003", "H000004", "H000005"])
        self.assertEqual(new["reviews"]["H000001"], ["revise"] * 3)
        self.assertEqual(new["reviews"]["H000002"], ["reject"])
        rows = trace["records"]
        rows["events"] = [e for e in rows["events"] if e["kind"] != "retry_authorized"]
        trace["checksum"] = module["digest"](rows)
        with self.assertRaisesRegex(ValueError, "authorized"):
            module["check"](trace)
        rows["calls"][0]["result"]["question"] = "changed"
        trace["checksum"] = module["digest"](rows)
        with self.assertRaisesRegex(ValueError, "old calls changed"):
            module["check"](trace)

    def test_a_follow_up_cannot_be_archived_as_complete_before_the_intervention(self):
        from test_methods import Scenario
        from test_supervisor import Scripted
        module = runpy.run_path(str(ROOT / "transcript.py"))
        case = Scenario()
        self.addCleanup(case.doCleanups)
        case.start()
        single = case.play(Scripted())
        with self.assertRaisesRegex(ValueError, "revised study"):
            module["extract"](single, single)


class ParentTests(unittest.TestCase):
    def test_observed_revision_improves_one_prediction_but_loses_the_vote(self):
        folder = ROOT / "batches"
        record = json.loads((folder / "results.json").read_text(encoding="utf-8"))
        ideas = record["ideas"]
        self.assertEqual(ideas["H000001"]["proposal"],
                         json.loads((folder / "prior.json").read_text(encoding="utf-8"))["candidate"])
        score = runpy.run_path(str(folder / "score.py"))["compare"](ideas)
        self.assertEqual([score[k]["mae"] for k in sorted(score)], [1.375, 0, 0, 1.225])
        self.assertEqual(score["H000004"]["delta"], -0.15)
        self.assertEqual(score["H000004"]["parents"], ["H000001"])
        calls = record["calls"]
        self.assertEqual(len(calls), 30)
        self.assertEqual(sum(x["tokens"] for x in calls), 1096828)
        self.assertEqual(calls[19]["answer"]["choice"], "evolve/H000001")
        self.assertIn("18.6", calls[18]["answer"]["explore"])
        self.assertEqual(record["contributions"]["H000004"]["source"], "feedback/1")
        for item in ideas.values():
            if item["job"] is None:
                continue
            answer = next(c["answer"] for c in calls if c["job"] == item["job"])
            self.assertEqual(item["proposal"], {k: answer[k] for k in item["proposal"]})
        self.assertEqual(record["matches"][-1]["pair"], ["H000001", "H000004"])
        self.assertEqual(record["matches"][-1]["winner"], "H000001")

    def test_equal_training_fit_and_parent_delta_use_all_six_unseen_cases(self):
        import copy
        score = runpy.run_path(str(ROOT / "batches/score.py"))
        parent = json.loads((ROOT / "batches/prior.json").read_text(encoding="utf-8"))["candidate"]
        answers = score["reference"]()
        child = copy.deepcopy(parent)
        for row in child["forecasts"]:
            row["value"] = str(answers[row["case_id"]])
        half = copy.deepcopy(child)
        half["forecasts"][0]["value"] = "18"
        pool = {
            "A": dict(proposal=parent, parents=[]), "B": dict(proposal=half, parents=[]),
            "C": dict(proposal=child, parents=["A", "B"]),
        }
        scores = score["compare"](pool)
        self.assertEqual(scores["A"]["mae"], 1.375)
        self.assertEqual(scores["C"]["delta"], -0.5)
        self.assertEqual(scores["C"]["mae"], 0)
        self.assertEqual(scores["C"]["against_draft"], -1.375)
        for invalid in ("18 s", "NaN", "18 或 20"):
            child["forecasts"][0]["value"] = invalid
            self.assertIsNone(score["compare"](pool)["C"]["mae"])
        child["forecasts"].pop(0)
        self.assertIsNone(score["compare"](pool)["C"]["delta"])


class DecisionExample(unittest.TestCase):
    def test_replay_separates_supplied_work_from_the_actual_overruling_decision(self):
        check = runpy.run_path(str(ROOT / "decision/replay.py"))
        result = check["verify"]()
        self.assertEqual(result["entries"], dict(controlled=11, codex=2, reported_tokens=63101))
        self.assertEqual(result["suggested"], "observation/H000001")
        self.assertEqual(result["choice"], "finish")
        self.assertEqual(result["point_separation"], ["P1", "P3", "P4"])
        self.assertEqual(result["guaranteed"], ["P3"])
        self.assertIn("P3", result["conclusion"])
        self.assertIn("[8.4,9.6]", result["revision_rule"])
        self.assertIn("[5.4,6.6]", result["revision_rule"])

    def test_touching_closed_error_intervals_cannot_guarantee_discrimination(self):
        from fractions import Fraction
        choices = runpy.run_path(str(ROOT / "decision/replay.py"))["feasible"]
        self.assertEqual(choices(Fraction(1, 2), 3), ["P3"])
        self.assertEqual(choices(Fraction(49, 100), 3), ["P1", "P3"])
        self.assertEqual(choices(Fraction(3, 5), 5), ["P3", "P4"])
        self.assertEqual(choices(Fraction(3, 2), 3), [])
