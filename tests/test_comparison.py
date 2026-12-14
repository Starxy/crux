import tempfile
import unittest
from pathlib import Path

from crux.adapters.base import Response
from crux.adapters.fake import FakeAdapter
from crux.budget import budget_status, create_budget
from crux.comparison import compare, matched_baseline
from crux.files import read_json
from crux.models import ScientistInput
from crux.storage import verify
from crux.workflow.replay import replay_run
from crux.workflow.runner import resume, retry, start
from tests.support import Fault, small


class CompareTests(unittest.IsolatedAsyncioTestCase):
    async def test_same_attempt_budget_sequential_self_revision_and_isolated_inputs(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            search, original = await start(root, small(), FakeAdapter())
            solo, partial = await start(*matched_baseline(search, "fake"), FakeAdapter(), pause_after=2)
            self.assertEqual(partial["status"], "paused")
            _, done = await resume(solo, FakeAdapter())
            self.assertEqual(len(done["drafts"]), 6)
            self.assertEqual(verify(search), original)
            self.assertEqual((await replay_run(solo))["new_calls"], 0)
            for i in range(1, 7):
                data = read_json(solo/f"tasks/solo-{i}/1/request.json")["data"]
                self.assertEqual(data["remaining_attempts"], 7-i)
                self.assertFalse(set(data) & {"targets", "standings", "reviews", "research_plan", "advice"})
                if i > 1:
                    self.assertEqual(data["previous_draft"], read_json(solo/f"tasks/solo-{i-1}/1/response.json"))
                else:
                    self.assertNotIn("previous_draft", data)
            self.assertEqual(done["origins"]["H001"], "solo-6")
            report = compare(solo, search)
            self.assertTrue(report["calls_matched"])
            self.assertEqual(report["baseline"]["calls"], 6)
            self.assertEqual(report["ideate"]["calls"], 6)
            self.assertEqual(report["ideate"]["distinct_sources_cited"], 1)
            self.assertIsNone(report["baseline"]["eligible"])
            for bad in (small(limits={"max_agent_invocations": 15}), small(with_evidence=False), small()):
                if bad.inputs.evidence and bad.config.limits.max_agent_invocations == 20:
                    bad.scientist = ScientistInput(criteria=["extra"])
                other, _ = await start(root, bad, FakeAdapter())
                with self.assertRaisesRegex(ValueError, "identical"):
                    compare(solo, other)
            with self.assertRaisesRegex(ValueError, "baseline"):
                compare(search, solo)
            other, _ = await start(root, small(), FakeAdapter())
            with self.assertRaisesRegex(ValueError, "different search"):
                compare(solo, other)
            with self.assertRaisesRegex(ValueError, "backend"):
                matched_baseline(search, "codex")
            with self.assertRaises(ValueError):
                matched_baseline(solo, "fake")
            paused, _ = await start(root, small(), FakeAdapter(), pause_after=1)
            with self.assertRaisesRegex(ValueError, "completed"):
                compare(solo, paused)
            with self.assertRaises(ValueError):
                matched_baseline(paused, "fake")

    async def test_prior_failures_count_even_if_retried(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            failed, _ = await start(root, small(), Fault("exit"))
            search, _ = await retry(failed, FakeAdapter())
            solo, done = await start(*matched_baseline(search, "fake"), FakeAdapter())
            self.assertEqual(done["calls"], 7)
            metrics = compare(solo, search)["ideate"]
            self.assertEqual(metrics["calls"], 7)
            self.assertEqual(metrics["failed_attempts"], 1)

    async def test_control_retries_cost_slots_and_both_limits_are_enforced(self):
        class RetryOnce(FakeAdapter):
            async def invoke(self, request, *, workdir):
                if request.id == "solo-1" and workdir.name == "1":
                    return Response(b"{}")
                return await super().invoke(request, workdir=workdir)

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            failed, _ = await start(root, small(limits={"max_agent_invocations": 6}), Fault("exit"))
            search, _ = await retry(failed, FakeAdapter())
            solo, done = await start(*matched_baseline(search, "fake"), RetryOnce())
            self.assertEqual(done["calls"], 6)
            self.assertEqual(len(done["drafts"]), 5)
            self.assertEqual((await replay_run(solo))["recorded_calls"], 6)
            report = compare(solo, search)
            self.assertFalse(report["calls_matched"])
            self.assertEqual(report["baseline_target"], 6)
            self.assertEqual(report["ideate"]["calls"], 7)
            create_budget(root, "control", "fake", 2)
            _, capped = await start(*matched_baseline(search, "fake", "control"), FakeAdapter())
            self.assertEqual((capped["status"], capped["calls"]), ("incomplete", 2))
            self.assertEqual(budget_status(root, "control")["remaining"], 0)
