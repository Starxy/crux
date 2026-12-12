"""Agent modes are workflow choices, independent of backend and concurrency."""

import tempfile
import unittest
from pathlib import Path

from crux.adapters.base import Response
from crux.adapters.fake import FakeAdapter
from crux.config import Config
from crux.files import read_json
from crux.protocol import snapshot
from crux.storage import RunSpec, verify
from crux.workflow.runner import resume, retry, start
from tests.test_assessment import spec
from tests.test_contracts import ROOT


class ModeConfigTests(unittest.TestCase):
    def test_default_templates_and_invalid_modes(self):
        self.assertEqual(Config().agent_mode, "multi")
        for mode in ("single", "multi"):
            template = read_json(ROOT / "templates" / f"{mode}.json")
            config = Config.model_validate(template)
            self.assertEqual(config.agent_mode, mode)
            self.assertEqual(config.execution.default_backend, "fake")
        for invalid in (True, None, 1, "parallel", "", "Single"):
            with self.subTest(mode=invalid), self.assertRaises(ValueError):
                Config.model_validate({"agent_mode": invalid})

    def test_legacy_snapshots_and_baseline_isolation(self):
        for workflow, expected in (("baseline", "single"), ("ideate", "multi"), ("assess", "multi")):
            data = spec(workflow).model_dump()
            del data["config"]["agent_mode"]
            self.assertEqual(RunSpec.model_validate(data).config.agent_mode, expected)
        shared = Config(agent_mode="multi")
        setup = spec("baseline")
        baseline = RunSpec(**{**setup.model_dump(), "config": shared})
        self.assertEqual(shared.agent_mode, "multi")
        self.assertEqual(baseline.config.agent_mode, "single")


class WorkflowModeTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    async def test_single_assessment_is_one_combined_review(self):
        setup = spec(agent_mode="single", limits={"max_agent_invocations": 1})
        path, result = await start(self.root, setup, FakeAdapter())
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(result["calls"], 1)
        self.assertEqual([r["role"] for r in result["reviews"]], ["solo"])
        self.assertEqual(result["decisions"][0]["inputs"], ["assess-solo-Q001"])
        report = (path / "report.md").read_text("utf-8")
        self.assertIn("综合审查", report)
        self.assertNotIn("独立审查", report)
        request = read_json(path / "tasks/assess-solo/1/request.json")
        for focus in ("研究空白", "机制", "实验"):
            self.assertIn(focus, request["instructions"])
        self.assertEqual(read_json(path / "run.json")["config"]["agent_mode"], "single")
        self.assertEqual(read_json(path / "tasks/assess-solo/1/result.json")["agent_mode"], "single")
        self.assertEqual(verify(path)["agent_mode"], "single")
        self.assertEqual((await resume(path, FakeAdapter()))[1], result)

    async def test_single_review_does_not_bypass_evidence_gate(self):
        setup = spec(agent_mode="single")
        for item in setup.inputs.evidence:
            item.verification_status = "metadata_verified"
        _, result = await start(self.root, setup, FakeAdapter())
        self.assertEqual(result["reviews"][0]["verdict"], "eligible")
        self.assertEqual(result["decisions"][0]["outcome"], "blocked")

    async def test_multi_serial_keeps_independent_tasks_and_resumes(self):
        setup = spec(agent_mode="multi", limits={"max_concurrent_agents": 1})
        path, partial = await start(self.root, setup, FakeAdapter(), pause_after=1)
        self.assertEqual(partial["status"], "paused")
        _, result = await resume(path, FakeAdapter())
        self.assertEqual(result["calls"], 3)
        self.assertEqual(result["agent_mode"], "multi")
        self.assertEqual([r["role"] for r in result["reviews"]], ["domain", "method", "experiment"])

    async def test_single_ideation_preserves_size_and_baseline_contract(self):
        params = {"generation": {"workers": 3, "ideas_per_worker": 2},
                  "limits": {"max_agent_invocations": 1}}
        single = spec("ideate", agent_mode="single", **params)
        path, result = await start(self.root, single, FakeAdapter())
        old_path, old = await start(self.root, spec("baseline", **params), FakeAdapter())
        self.assertEqual(result["workflow"], "ideate")
        self.assertEqual(result["agent_mode"], "single")
        self.assertEqual(result["calls"], 1)
        self.assertEqual(len(result["hypotheses"]), 6)
        self.assertEqual(result["hypotheses"], old["hypotheses"])
        self.assertEqual(read_json(path / "tasks/solo/1/request.json"),
                         read_json(old_path / "tasks/solo/1/request.json"))
        for key in ("reviews", "matches", "ranking", "decisions", "selections"):
            self.assertFalse(result[key])
        self.assertIn("候选仍待审查", (path / "report.md").read_text("utf-8"))
        self.assertFalse((path / "matches").exists())
        with self.assertRaisesRegex(ValueError, "independent eligibility"):
            snapshot(path, self.root / "unused.json")

    async def test_single_failure_never_falls_back_to_multi(self):
        class Invalid(FakeAdapter):
            async def invoke(self, request, *, workdir):
                return Response(b'{"proposals":[]}')

        setup = spec("ideate", agent_mode="single", limits={"max_retries": 1})
        path, result = await start(self.root, setup, Invalid())
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["calls"], 2)
        self.assertEqual([d.name for d in (path / "tasks").iterdir()], ["solo"])
        _, final = await retry(path, FakeAdapter())
        self.assertEqual(final["agent_mode"], "single")
        self.assertEqual(final["calls"], 1)
        self.assertEqual(final["status"], "succeeded")

    async def test_paused_retry_keeps_single_mode_and_consumed_budget(self):
        class FailOnce(FakeAdapter):
            async def invoke(self, request, *, workdir):
                return Response(b"{}")

        config = spec(agent_mode="single", limits={"max_agent_invocations": 2})
        path, first = await start(self.root, config, FailOnce(), pause_after=1)
        self.assertEqual(first["status"], "paused")
        self.assertEqual(first["calls"], 1)
        _, result = await resume(path, FakeAdapter())
        self.assertEqual(result["agent_mode"], "single")
        self.assertEqual(result["calls"], 2)
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(len(result["reviews"]), 1)
        self.assertEqual(result["reviews"][0]["role"], "solo")
