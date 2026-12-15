"""Independent arithmetic for the synthetic paired update and calibration trial."""
import json
import runpy
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1] / "examples" / "research-loop"
CHECK = runpy.run_path(str(ROOT / "replay.py"))


class ResearchLoopExamples(unittest.TestCase):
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
