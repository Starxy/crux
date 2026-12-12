import tempfile
import unittest
from pathlib import Path

from crux.adapters.fake import FakeAdapter
from crux.comparison import compare
from crux.workflow.runner import retry, start
from tests.test_assessment import Fault
from tests.test_assessment import spec


class CompareTests(unittest.IsolatedAsyncioTestCase):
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
