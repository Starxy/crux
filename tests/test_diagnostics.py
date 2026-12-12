"""Offline reconstruction, including partial Codex streams and old snapshots."""

import io
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from crux.adapters.base import Response
from crux.adapters.codex import invoke_process
from crux.adapters.fake import FakeAdapter
from crux.cli import main
from crux.comparison import accounting, compare
from crux.diagnostics import diagnose
from crux.files import parse_json
from crux.storage import Run, verify
from crux.workflow.runner import resume, retry, start
from tests.test_assessment import Fault, spec


class DiagnosticTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    async def test_shared_ancestor_and_repeated_paths_count_once(self):
        class Metered(FakeAdapter):
            async def invoke(self, request, *, workdir):
                response = await super().invoke(request, workdir=workdir)
                response.usage = {"input_tokens": 7}
                if request.role == "experiment" and self.fail:
                    response.exit_code = 1
                return response

        adapter = Metered()
        adapter.fail = True
        parent, _ = await start(self.root, spec(), adapter)
        adapter.fail = False
        left, _ = await retry(parent, adapter)
        right, _ = await retry(parent, adapter)
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(main(["diagnose", str(right), str(left), str(left)]), 0)
        report = parse_json(output.getvalue())
        self.assertEqual(len(report["runs"]), 3)
        self.assertEqual(report["calls_by_backend"], {"fake": 5})
        self.assertEqual(report["usage"], {"input_tokens": 35})
        self.assertEqual(report["succeeded_attempts"], 4)
        self.assertEqual(report["selected_only"]["calls"], 2)
        self.assertEqual(report["selected_only"]["usage"], {"input_tokens": 14})
        self.assertFalse(report["runs"][0]["selected"])
        self.assertEqual(len(report["attempts"]), 5)
        self.assertEqual(diagnose(parent, left, right)["selected_only"]["calls"], 5)
        self.assertEqual(diagnose(left, right)["attempts"], report["attempts"])

    async def test_snapshot_aliases_conflicting_ids_and_wrong_parent(self):
        parent, _ = await start(self.root, spec(), Fault("exit"))
        child, _ = await retry(parent, FakeAdapter())
        other, _ = await start(self.root, spec(agent_mode="single"), FakeAdapter())
        renamed = self.root / "different"
        shutil.copytree(other, renamed)
        with self.assertRaisesRegex(ValueError, "different IDs"):
            diagnose(other, renamed)
        wrong = self.root / "copy" / parent.name
        shutil.copytree(other, wrong)
        with self.assertRaisesRegex(ValueError, "conflicting manifests"):
            diagnose(parent, wrong)
        copied = self.root / "copy" / child.name
        shutil.copytree(child, copied)
        with self.assertRaisesRegex(ValueError, "parent manifest changed"):
            diagnose(copied)

    async def test_mixed_backend_totals_distinguish_local_fixtures(self):
        local, _ = await start(self.root, spec(), FakeAdapter())
        stub, solo = FakeAdapter(), spec(agent_mode="single")
        stub.name = solo.backend = "codex"  # offline stub, no CLI invocation
        online, _ = await start(self.root, solo, stub)
        report = diagnose(local, online)
        self.assertEqual(report["calls_by_backend"], {"fake": 3, "codex": 1})
        self.assertEqual(report["missing_usage"], 4)
        self.assertNotIn("status", report)

    async def test_history_keeps_failures_and_does_not_count_reuse(self):
        class FailLast(FakeAdapter):
            async def invoke(self, request, *, workdir):
                if request.role == "experiment":
                    return Response(exit_code=2)
                response = await super().invoke(request, workdir=workdir)
                response.usage = {"input_tokens": 10}
                return response

        original, _ = await start(self.root, spec(), FailLast(), pause_after=1)
        self.assertEqual(diagnose(original)["calls"], 1)
        await resume(original, FailLast())
        failed, _ = await retry(original, FailLast())
        final, summary = await retry(failed, FakeAdapter())
        report = diagnose(final)
        self.assertEqual([r["calls"] for r in report["runs"]], [3, 1, 1])
        self.assertEqual([r["inherited_slots"] for r in report["runs"]], [0, 2, 2])
        self.assertEqual(report["runs"][0]["reused_tasks"], ["assess-domain"])
        self.assertEqual(report["calls"], 5)
        self.assertEqual(report["failed_attempts"], 2)
        self.assertEqual(report["attempts"][2]["failure_stage"], "process_exit")
        self.assertEqual(report["usage"], {"input_tokens": 20})
        self.assertEqual(report["missing_usage"], 3)
        attempts, calls, elapsed = accounting(final, summary)
        self.assertEqual(attempts[0]["id"], "assess-experiment")
        self.assertEqual((calls, elapsed), (report["calls"], report["wall_seconds"]))
        solo, _ = await start(self.root, spec(agent_mode="single"), FakeAdapter())
        metrics = compare(solo, final)["multi"]
        for key in ("usage", "usage_reports", "calls", "wall_seconds", "failed_attempts"):
            self.assertEqual(report[key], metrics[key])
        (original / "events.jsonl").write_text("", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "changed artifact"):
            diagnose(final)

    async def test_validation_retry_and_last_visible_event(self):
        path, _ = await start(self.root, spec(), Fault("wrong"))
        attempts = diagnose(path)["attempts"]
        domain = [a for a in attempts if a["task"] == "assess-domain"]
        self.assertEqual([a["attempt"] for a in domain], [1, 2])
        self.assertEqual(domain[0]["failure_stage"], "output_validation")
        self.assertEqual(domain[1]["state"], "succeeded")
        self.assertIsNone(domain[1]["last_cli_event"])
        self.assertIsNone(domain[1]["failure_stage"])

    async def test_local_timeout_captures_cleanup_and_ignores_partial_line(self):
        class LocalProcess:
            name, version = "codex", "test"

            async def invoke(self, request, *, workdir):
                program = (
                    "import time\n"
                    "print('{\"type\":\"turn.started\",\"message\":\"private\"}')\n"
                    "print('{', flush=True)\n"
                    "time.sleep(20)\n"
                )
                return await invoke_process([sys.executable, "-c", program], workdir, b"", workdir)

        setup = spec(agent_mode="single", limits={"per_task_timeout_seconds": 1, "max_retries": 0})
        setup.backend = "codex"
        path, _ = await start(self.root, setup, LocalProcess())
        before = (path / "events.jsonl").read_bytes()
        output = io.StringIO()
        with patch("crux.cli.CodexAdapter", side_effect=AssertionError), redirect_stdout(output):
            self.assertEqual(main(["diagnose", str(path)]), 0)
        self.assertNotIn("private", output.getvalue())
        report = parse_json(output.getvalue())
        self.assertEqual(report["timeouts"], 1)
        attempt = report["attempts"][0]
        self.assertEqual(attempt["last_cli_event"], "turn.started")
        self.assertEqual(attempt["failure_stage"], "after_cli_event")
        self.assertIsNone(attempt["usage"])
        timing = attempt["timings"]
        self.assertLessEqual(timing["spawn_seconds"], timing["first_stdout_seconds"])
        self.assertLessEqual(timing["first_stdout_seconds"], timing["interrupted_seconds"])
        self.assertGreaterEqual(timing["cleanup_seconds"], 0)
        self.assertEqual(before, (path / "events.jsonl").read_bytes())
        self.assertEqual(verify(path)["status"], "failed")

    def test_legacy_and_missing_results_remain_unknown(self):
        run = Run.create(self.root, spec())
        self.addCleanup(run.ledger.close)
        run.event("started", task="old", attempt=1)
        run.record("tasks/old/1/result.json", {
            "id": "old", "attempts": 1, "state": "failed", "error": "timeout",
            "cli_version": "legacy", "model": None, "usage": {}, "duration_seconds": 3,
        })
        run.event("started", task="lost", attempt=1)
        run.finish({"calls": 2, "status": "blocked"}, "old")
        # Files outside the manifest are not observations.
        (run.path / "tasks/old/1/stdout.jsonl").write_bytes(b'{"type":"turn.completed"}')
        report = diagnose(run.path)
        self.assertEqual(report["missing_results"], 1)
        self.assertEqual(report["missing_usage"], 2)
        old, lost = report["attempts"]
        self.assertEqual(old["duration_seconds"], 3)
        self.assertEqual(old["failure_stage"], "unknown")
        self.assertTrue(all(v is None for v in old["timings"].values()))
        self.assertEqual(lost["failure_stage"], "missing_result")
        self.assertIsNone(lost["duration_seconds"])

    async def test_reject_tampered_logs_from_cli(self):
        path, _ = await start(self.root, spec(), FakeAdapter())
        (path / "tasks/assess-domain/1/stdout.jsonl").write_bytes(b"tampered")
        with redirect_stderr(io.StringIO()) as errors:
            self.assertEqual(main(["diagnose", str(path)]), 2)
        self.assertIn("changed artifact", errors.getvalue())
