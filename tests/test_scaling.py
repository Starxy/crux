"""End-to-end scoring on synthetic, isolated studies. No provider credentials or paid work."""
import asyncio
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "examples/scaling"))
import matrix


class MatrixTests(unittest.TestCase):
    def test_frozen_balanced_design_and_isolated_worker_material(self):
        design = matrix.locked()
        rows = list(matrix.schedule(design))
        self.assertEqual(len(set(rows)), 16)
        self.assertEqual(len({row[0] for row in rows}), 2)
        self.assertEqual(design["points"], [6, 10, 22])
        for problem, repeat, arm in rows:
            public = matrix.question(design, problem)
            self.assertEqual(set(public), {"goal", "criterion", "cases", "sources"})
            self.assertEqual(len(public["cases"]), 6)
            self.assertNotIn("rule", str(public))
            self.assertNotIn("outcomes", str(public))
        for start in range(0, 16, 4):
            self.assertEqual({i[2] for i in rows[start:start+4]}, set(design["arms"]))

    def test_trial_goes_through_the_real_runtime_and_records_actual_budget(self):
        with tempfile.TemporaryDirectory() as folder:
            design = matrix.locked()
            trial = ("sequence", 1, "full")
            manifest = matrix.manifest(design)
            run = asyncio.run(matrix.execute(Path(folder) / "test", design, trial, manifest))
            self.assertEqual(run["state"]["captured"][:2], [6, 10])
            self.assertLessEqual(run["status"]["usage"]["calls"], 22)
            self.assertTrue(any(c["packet"]["action"] == "evolve" for c in run["calls"]))
            self.assertEqual(run["status"]["usage"]["unmetered"], len(run["calls"]))
            self.assertTrue(all(c["receipt"]["provider"] == "fixture" for c in run["calls"]))
            self.assertTrue(matrix.verify(run, trial, design, manifest))
            run["state"]["config"]["model"] = "different"
            with self.assertRaises(ValueError):
                matrix.verify(run, trial, design, manifest)


class MetricTests(unittest.TestCase):
    def test_invalid_values_do_not_become_hits_smaller_error_or_a_made_up_rank(self):
        import measure
        truth = measure.reveal(matrix.locked(True), "sequence")
        for bad in ["error", "1 to 4", "nan", "inf", "1e600", "3kg", "1_0"]:
            self.assertIsNone(measure.values(dict(forecasts=[dict(case_id=k, value=bad) for k in truth]),
                                             truth))
        unranked = dict(standings=dict(unrated=["H000001"], groups=[]))
        self.assertFalse(measure.leaders(unranked))
        self.assertFalse(measure.leaders(dict(standings=dict(unrated=[], groups=[
            [dict(id="A", elo=1230)], [dict(id="B", elo=1250)]]))))

    def test_old_errors_can_recur_but_a_reversal_is_not_the_same_error(self):
        import measure
        a = dict(at=2, errors={("q1", -1), ("q2", 1)}, exposure=0)
        b = dict(at=11, errors={("q1", -1), ("q2", -1)}, exposure=2)
        c = dict(at=19, errors=set(), exposure=3)
        self.assertIsNone(measure.recurrence([a])["fraction"])
        self.assertIsNone(measure.recurrence([dict(a, errors=set()), b])["fraction"])
        self.assertEqual(measure.recurrence([a, b, c])["fraction"], .5)
        self.assertTrue(measure.recurrence([a, b, c])["received_feedback"])

    def test_exact_frozen_and_early_termination_have_distinct_pair_counts(self):
        import measure
        with tempfile.TemporaryDirectory() as folder:
            design = matrix.locked(True)
            manifest = matrix.manifest(design)
            trial = ("sequence", 1, "full")
            run = asyncio.run(matrix.execute(Path(folder) / "run", design, trial, manifest))
            rows = measure.points(run, design, trial)
            self.assertEqual([r["at"] for r in rows], [6, 10, 22])
            self.assertIsNone(rows[0]["recommended_mae"])
            self.assertLess(rows[-1]["calls"], 22)
            self.assertFalse(rows[-1]["exact"])
            self.assertEqual(rows[-1]["proposals"], 3)
            self.assertEqual(len(rows[-1]["children"]), 1)
            self.assertEqual(rows[-1]["unmetered"], rows[-1]["calls"])
            self.assertIsNotNone(rows[-1]["recommended_mae"])
            run["status"]["status"] = "needs_resolution"
            self.assertEqual(measure.points(run, design, trial)[-1]["availability"], "missing")
            self.assertFalse(measure.points(run, design, trial)[-1].get("exact"))


class ReviewerTests(unittest.TestCase):
    def test_blinding_linkage_and_human_declarations(self):
        import reviewers
        import copy
        design = matrix.locked()
        trial = ("sequence", 1, "full")
        manifest = matrix.manifest(design)
        with tempfile.TemporaryDirectory() as folder:
            run = asyncio.run(matrix.execute(Path(folder) / "run", design, trial, manifest))
            pack, private = reviewers.blind([(trial, run)])
        self.assertEqual(len(pack["items"]), 3)
        raw = matrix.encode(pack)
        for token in ["H00000", "sequence-1-full", "admit", "evolve", "feedback", "winner",
                      "elo", "notebook", "context", "parents", "job", "experimenter"]:
            self.assertNotIn(token, raw)
        self.assertEqual(len(private["mapping"]), 3)
        first = pack["items"][0]["code"]
        response = dict(pack=pack["pack"], reviewer="synthetic tester", independent=True,
                        prior_access=False, conflict="none", ratings=[
                            dict(code=first, correctness=1, falsifiability=0, increment=2,
                                 evidence="controlled test", reason="example")])
        result = reviewers.link(pack, private, [response])
        self.assertEqual(result["missing"], 2)
        self.assertEqual(result["declared_blind"], 1)
        self.assertEqual(reviewers.link(pack, private, [dict(response, prior_access=True)])["declared_blind"], 0)
        with self.assertRaises(ValueError):
            reviewers.link(pack, private, [response, response])
        bad = copy.deepcopy(response)
        bad["ratings"][0]["increment"] = 3
        with self.assertRaises(ValueError):
            reviewers.link(pack, private, [bad])
        pack["items"][0]["proposal"]["claim"] += " edited"
        with self.assertRaises(ValueError):
            reviewers.link(pack, private, [response])
