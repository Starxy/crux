import tempfile
import unittest
from pathlib import Path

from crux.adapters.fake import FakeAdapter
from crux.comparison import compare
from crux.workflow.runner import retry, start
from tests.test_assessment import Fault, spec


class CompareTests(unittest.IsolatedAsyncioTestCase):
    async def test_compare_modes_within_each_workflow(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)

            async def run(workflow, mode, **options):
                setup = spec(workflow, agent_mode=mode, **options)
                path, _ = await start(root, setup, FakeAdapter())
                return path

            single = await run("assess", "single")
            multi = await run("assess", "multi")
            assessment = compare(single, multi)
            self.assertEqual(assessment["workflow"], "assess")
            self.assertEqual(assessment["single"]["review_verdicts"], {"solo": "eligible"})
            self.assertEqual(assessment["multi"]["reviews"], 3)
            self.assertEqual(assessment["multi"]["outcome"], "eligible")
            self.assertEqual(assessment["multi"]["evidence_ids"], ["E01"])
            for left, right in ((single, single), (multi, multi), (multi, single)):
                with self.assertRaisesRegex(ValueError, "agent run"):
                    compare(left, right)
            solo = await run("ideate", "single")
            team = await run("ideate", "multi")
            ideas = compare(solo, team)
            self.assertEqual(ideas["workflow"], "ideate")
            self.assertEqual(ideas["single"]["initial_candidates"], ideas["multi"]["initial_candidates"])
            self.assertIsNone(ideas["single"]["eligible"])
            self.assertEqual(ideas["single"]["comparisons"], 0)
            self.assertEqual(ideas["multi"]["comparisons"], 4)
            self.assertEqual(ideas["multi"]["children"], 1)
            with self.assertRaisesRegex(ValueError, "same workflow"):
                compare(solo, multi)
            limited = await run("assess", "single", limits={"max_agent_invocations": 1})
            with self.assertRaisesRegex(ValueError, "identical"):
                compare(limited, multi)

    async def test_single_and_multi_honor_evidence_gate_in_comparison(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            solo, _ = await start(root, spec(agent_mode="single", with_evidence=False), FakeAdapter())
            team, _ = await start(root, spec(agent_mode="multi", with_evidence=False), FakeAdapter())
            output = compare(solo, team)
            for mode in ("single", "multi"):
                self.assertEqual(output[mode]["agent_mode"], mode)
                self.assertEqual(output[mode]["outcome"], "blocked")
                self.assertEqual(output[mode]["evidence_ids"], [])

    async def test_accounting_and_equal_limits(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            generation = {"workers": 1, "ideas_per_worker": 2}
            short = {"generation": generation, "evolution": {"max_rounds": 0}}
            solo, _ = await start(root, spec("baseline", **short), FakeAdapter())
            structured, _ = await start(root, spec("ideate", **short), FakeAdapter())
            output = compare(solo, structured)
            self.assertEqual(output["baseline"]["calls"], 1)
            self.assertEqual(output["ideate"]["calls"], 5)
            self.assertEqual(output["ideate"]["distinct_sources_cited"], 1)
            self.assertEqual(output["ideate"]["usage_reports"], 0)
            self.assertIsNone(output["baseline"]["eligible"])
            different, _ = await start(root, spec("baseline"), FakeAdapter())
            with self.assertRaisesRegex(ValueError, "identical"):
                compare(different, structured)
            paused, _ = await start(root, spec("ideate", **short), FakeAdapter(), pause_after=1)
            with self.assertRaisesRegex(ValueError, "completed"):
                compare(solo, paused)

    async def test_parent_attempts_have_cost_and_project_labels_are_separate(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            short = {"generation": {"workers": 1}, "evolution": {"max_rounds": 0}}
            baseline = spec("baseline", **short)
            baseline.inputs.question.project_id = "solo"
            solo, _ = await start(root, baseline, FakeAdapter())
            failed, _ = await start(root, spec("ideate", **short), Fault("exit"))
            successful, _ = await retry(failed, FakeAdapter())
            output = compare(solo, successful)
            self.assertEqual(output["ideate"]["calls"], 6)
            self.assertEqual(output["ideate"]["failed_attempts"], 1)
            self.assertEqual(output["ideate"]["final_run_slots"], 5)
            baseline.inputs.question.statement = "another question"
            other, _ = await start(root, baseline, FakeAdapter())
            with self.assertRaisesRegex(ValueError, "identical"):
                compare(other, successful)
