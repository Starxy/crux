import asyncio
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path

from crux.adapters.base import Response
from crux.adapters.fake import FakeAdapter
from crux.files import parse_json
from crux.ledger import Ledger
from crux.models import Task
from crux.storage import Run, verify
from crux.workflow.runner import resume, retry, start
from tests.support import small, spec


class Tracked(FakeAdapter):
    def __init__(self):
        self.active = self.peak = 0
        self.started = asyncio.Event()
        self.release = asyncio.Event()

    async def invoke(self, request, *, workdir):
        if request.kind == "plan":
            return await super().invoke(request, workdir=workdir)
        self.active += 1
        self.peak = max(self.peak, self.active)
        self.started.set()
        try:
            await self.release.wait()
            return await super().invoke(request, workdir=workdir)
        finally:
            self.active -= 1


class RecoveryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    async def test_pause_reuses_results_across_multiple_stages(self):
        path, result = await start(self.root, spec("ideate"), FakeAdapter(), pause_after=5)
        self.assertEqual(result["status"], "paused")
        self.assertEqual(verify(path)["calls"], 5)
        _, partial = await resume(path, FakeAdapter(), pause_after=2)
        self.assertEqual(partial["calls"], 7)
        _, final = await resume(path, FakeAdapter())
        self.assertEqual(final["status"], "succeeded")
        self.assertEqual(final["calls"], 20)
        self.assertEqual(verify(path), final)
        self.assertEqual((await resume(path, FakeAdapter()))[1], final)
        events = [parse_json(line) for line in (path / "events.jsonl").read_text("utf-8").splitlines()]
        invoked = [e["task"] for e in events if e["event"] == "started"]
        self.assertEqual(len(set(invoked)), len(invoked))
        self.assertEqual(len(invoked), 20)

    async def test_explicit_retry_preserves_failed_run_and_inherits_successes(self):
        class FailLast(FakeAdapter):
            async def invoke(self, request, *, workdir):
                if request.kind == "overview":
                    return Response(exit_code=1)
                return await super().invoke(request, workdir=workdir)

        failed, original = await start(self.root, small(), FailLast())
        self.assertEqual(original["status"], "failed")
        child, result = await retry(failed, FakeAdapter())
        self.assertNotEqual(child, failed)
        self.assertEqual(verify(failed), original)
        self.assertEqual(verify(child), result)
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(result["calls"], 6)
        self.assertEqual(result["parent"]["inherited_calls"], 5)
        with self.assertRaisesRegex(ValueError, "failed run"):
            await retry(child, FakeAdapter())

    async def test_concurrency_and_exclusive_lease(self):
        adapter = Tracked()
        running = asyncio.create_task(start(self.root, spec(), adapter))
        await asyncio.wait_for(adapter.started.wait(), 5)
        path = next(self.root.glob("projects/*/runs/*"))
        try:
            with self.assertRaisesRegex(ValueError, "already active"):
                await resume(path, FakeAdapter())
        finally:
            adapter.release.set()
        _, summary = await running
        self.assertEqual(summary["status"], "succeeded")
        self.assertEqual(adapter.peak, 2)

    async def test_expired_run_cannot_start_more_work(self):
        setup = spec(limits={"max_wall_clock_seconds": 1})
        setup.created_at = (datetime.now(UTC) - timedelta(seconds=2)).isoformat()
        path, result = await start(self.root, setup, FakeAdapter())
        self.assertEqual(result["status"], "incomplete")
        self.assertEqual(result["calls"], 0)
        self.assertEqual((await resume(path, FakeAdapter()))[1], result)

    async def test_cancel_then_resume_charges_started_attempts(self):
        adapter = Tracked()
        running = asyncio.create_task(start(self.root, spec(), adapter))
        await asyncio.wait_for(adapter.started.wait(), 5)
        running.cancel()
        path, result = await running
        self.assertEqual(result["status"], "cancelled")
        self.assertEqual(adapter.active, 0)
        _, final = await resume(path, FakeAdapter())
        self.assertEqual(final["status"], "succeeded")
        self.assertEqual(final["calls"], 20)
        self.assertEqual(result["calls"], 3)

    async def test_online_cancellation_does_not_resend(self):
        setup, adapter = spec(), Tracked()
        setup.backend = adapter.name = "codex"  # local stub, no child process
        running = asyncio.create_task(start(self.root, setup, adapter))
        await asyncio.wait_for(adapter.started.wait(), 5)
        running.cancel()
        path, result = await running
        with self.assertRaisesRegex(ValueError, "backend"):
            await resume(path, FakeAdapter())
        adapter.release.set()
        _, final = await resume(path, adapter)
        self.assertEqual(final["status"], "blocked")
        self.assertEqual(final["calls"], result["calls"])

    async def test_hash_mismatch_blocks_even_when_manifest_was_edited(self):
        path, _ = await start(self.root, spec(), FakeAdapter(), pause_after=1)
        (path / "tasks/plan/1/response.json").write_bytes(b"{}")
        with self.assertRaisesRegex(ValueError, "changed artifact"):
            await resume(path, FakeAdapter())
        (path / "manifest.json").write_bytes(b"{}")
        with self.assertRaisesRegex(ValueError, "manifest"):
            verify(path)

    async def test_finished_attempt_recovered_after_simulated_interruption(self):
        path, _ = await start(self.root, small(), FakeAdapter(), pause_after=1)
        ledger = Ledger(path)
        with ledger.transaction():
            ledger.db.execute("UPDATE tasks SET state='running',ended_at=NULL")
            ledger.db.execute("UPDATE run SET state='running',owner='stale',expires=0,manifest_hash=NULL")
        ledger.close()
        _, result = await resume(path, FakeAdapter())
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(result["calls"], 6)
        self.assertFalse((path / "tasks/plan/2").exists())

    def test_ledger_rejects_duplicate_claim_and_unmet_dependency(self):
        run = Run.create(self.root, spec())
        ledger = run.ledger
        self.addCleanup(ledger.close)
        task = Task(id="T1", type="review", inputs=[], dependencies=["T0"], output_schema="schema",
                    deadline_seconds=5, idempotency_key="task-1", attempts=0, state="pending")
        with self.assertRaisesRegex(ValueError, "dependency"):
            ledger.claim(task, 1)
        task.dependencies.clear()
        ledger.claim(task, 1)
        with self.assertRaisesRegex(ValueError, "cannot claim"):
            ledger.claim(task, 1)
        self.assertEqual(ledger.calls, 1)
        with self.assertRaisesRegex(ValueError, "limit"):
            ledger.claim(task.model_copy(update={"id": "T2", "idempotency_key": "task-2"}), 1)
