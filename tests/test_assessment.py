import asyncio
import tempfile
import unittest
from pathlib import Path

from crux.adapters.base import Response
from crux.adapters.fake import FakeAdapter
from crux.config import Config
from crux.files import digest, encode, load_inputs, parse_json, read_json
from crux.storage import RunSpec, now
from crux.workflow.runner import start
from tests.test_contracts import EXAMPLE


def spec(workflow="assess", *, with_evidence=True, **config):
    return RunSpec(
        workflow=workflow, backend="fake", created_at=now(),
        inputs=load_inputs(
            EXAMPLE / "research-goal.md", "demo",
            EXAMPLE / "evidence.json" if with_evidence else None, None,
        ),
        config=Config.model_validate(config),
    )


class Fault(FakeAdapter):
    def __init__(self, mode):
        self.mode = mode

    async def invoke(self, request, *, workdir):
        response = await super().invoke(request, workdir=workdir)
        if request.role != "domain" or workdir.name != "1":
            return response
        if self.mode == "timeout":
            await asyncio.sleep(5)
        if self.mode == "exit":
            return Response(response.body, exit_code=2, stderr=b"denied")
        if self.mode == "invalid":
            return Response(b'{"reviews": [')
        output = parse_json(response.body.decode())
        output["reviews"][0].update({
            "unknown": {"supporting_evidence": ["E99"]},
            "wrong": {"target_id": "Q999"},
            "adverse": {"verdict": "reject", "weaknesses": ["error"]},
        }[self.mode])
        return Response(encode(output))


class AssessmentTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    async def test_independent_views_and_manifest(self):
        path, summary = await start(self.root, spec(), FakeAdapter())
        self.assertEqual(summary["status"], "succeeded")
        self.assertEqual(summary["calls"], 3)
        self.assertEqual(summary["decisions"][0]["outcome"], "eligible")
        self.assertIn("离线模拟", (path / "report.md").read_text(encoding="utf-8"))
        requests = [read_json(file) for file in path.glob("tasks/*/1/request.json")]
        self.assertEqual({r["role"] for r in requests}, {"domain", "method", "experiment"})
        self.assertTrue(all(r["data"] == requests[0]["data"] for r in requests))
        self.assertNotIn("reviews", requests[0]["data"])
        for name, expected in read_json(path / "manifest.json").items():
            self.assertEqual(digest((path / name).read_bytes()), expected)

    async def test_missing_or_unverified_evidence_blocks_eligibility(self):
        metadata_only = spec()
        for record in metadata_only.inputs.evidence:
            record.verification_status = "metadata_verified"
        for inputs in [spec(with_evidence=False), metadata_only]:
            _, summary = await start(self.root, inputs, FakeAdapter())
            self.assertEqual(summary["decisions"][0]["outcome"], "blocked")

    async def test_bad_output_kept_and_retried_once(self):
        for mode in ("invalid", "wrong", "unknown", "timeout"):
            with self.subTest(mode=mode):
                config = spec(limits={"per_task_timeout_seconds": 1})
                path, summary = await start(self.root, config, Fault(mode))
                self.assertEqual(summary["status"], "succeeded")
                self.assertEqual(summary["calls"], 4)
                task = path / "tasks/assess-domain"
                self.assertEqual(read_json(task / "1/result.json")["state"], "retryable_failed")
                self.assertTrue((task / "1/response.json").exists())
                self.assertEqual(read_json(task / "2/result.json")["state"], "succeeded")

    async def test_bad_exit_overrides_valid_body(self):
        path, summary = await start(self.root, spec(), Fault("exit"))
        self.assertEqual(summary["status"], "failed")
        self.assertEqual(summary["decisions"], [])
        self.assertEqual((path / "tasks/assess-domain/1/stderr.log").read_bytes(), b"denied")

    async def test_hard_rejection_beats_majority(self):
        _, summary = await start(self.root, spec(), Fault("adverse"))
        self.assertEqual(summary["decisions"][0]["outcome"], "reject")
        self.assertEqual(len(summary["reviews"]), 3)

    async def test_hard_budget_includes_retries(self):
        path, summary = await start(
            self.root, spec(limits={"max_agent_invocations": 2}), Fault("invalid"),
        )
        self.assertEqual(summary["status"], "incomplete")
        self.assertEqual(summary["calls"], 2)
        self.assertEqual(summary["decisions"], [])
        self.assertIn("未完成", (path / "report.md").read_text(encoding="utf-8"))
