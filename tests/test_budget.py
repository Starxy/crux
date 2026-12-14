"""A local shared budget charges new attempts, including failures, exactly once."""

import asyncio
import io
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import crux
from crux.adapters.base import Response
from crux.adapters.fake import FakeAdapter
from crux.budget import budget_status, create_budget, location
from crux.cli import main
from crux.diagnostics import diagnose
from crux.files import parse_json, read_json
from crux.models import Task
from crux.storage import Run, verify
from crux.workflow.runner import resume, retry, start
from tests.support import EXAMPLE, small as spec
from tests.test_recovery import Tracked


class FailLast(FakeAdapter):
    async def invoke(self, request, *, workdir):
        if request.kind == "overview":
            return Response(exit_code=2)
        return await super().invoke(request, workdir=workdir)


class BudgetTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "研究 #1%"

    def setup_budget(self, limit, **options):
        setup = spec(**options)
        setup.budget = create_budget(self.root, "group", "fake", limit)
        return setup

    def status(self):
        return budget_status(self.root, "group")

    async def test_two_projects_pause_resume_and_stop_before_unfunded_work(self):
        setup = self.setup_budget(3)
        first, _ = await start(self.root, setup, FakeAdapter(), pause_after=1)
        other = spec()
        other.inputs.question.project_id = "another"
        other.budget = setup.budget
        second, finished = await start(self.root, other, FakeAdapter(), pause_after=1)
        self.assertEqual(finished["status"], "paused")
        _, result = await resume(first, FakeAdapter())
        self.assertEqual(result["status"], "incomplete")
        self.assertIn("共享预算", result["reason"])
        self.assertEqual(verify(first)["calls"], 2)
        self.assertEqual(self.status()["by_run"], {first.name: 2, second.name: 1})
        self.assertEqual(self.status()["remaining"], 0)
        self.assertEqual(diagnose(first, second)["calls"], 3)
        self.assertFalse((first / "tasks/r0-initial").exists())
        self.assertEqual(read_json(first / "run.json")["budget"], setup.budget.model_dump())
        self.assertIn("共享预算 group", (first / "report.md").read_text("utf-8"))

    async def test_auto_retry_cannot_exceed_shared_limit(self):
        class Invalid(FakeAdapter):
            async def invoke(self, request, *, workdir):
                return Response(b"{}")

        setup = self.setup_budget(1)
        path, result = await start(self.root, setup, Invalid())
        self.assertEqual(result["status"], "incomplete")
        self.assertEqual(self.status()["reserved"], 1)
        self.assertEqual(diagnose(path)["failed_attempts"], 1)
        self.assertFalse((path / "tasks/plan/2").exists())

    async def test_retry_branches_do_not_reset_or_double_charge(self):
        setup = self.setup_budget(7)
        first, _ = await start(self.root, setup, FailLast())
        create_budget(self.root, "other", "fake", 50)
        with self.assertRaisesRegex(ValueError, "cannot replace"):
            await retry(first, FakeAdapter(), budget="other")
        second, done = await retry(first, FakeAdapter())
        third, stopped = await retry(first, FakeAdapter(), budget="group")
        self.assertEqual(done["status"], "succeeded")
        self.assertEqual(stopped["status"], "incomplete")
        self.assertEqual(stopped["parent"]["inherited_calls"], 5)
        self.assertEqual(self.status()["by_run"], {first.name: 6, second.name: 1})
        self.assertEqual(diagnose(second, third)["calls"], 7)
        self.assertEqual(budget_status(self.root, "other")["reserved"], 0)

    async def test_explicit_budget_can_cover_new_costs_of_unbound_retry(self):
        failed, prior = await start(self.root, spec(), FailLast())
        self.assertNotIn("budget", prior)
        create_budget(self.root, "group", "fake", 1)
        path, result = await retry(failed, FakeAdapter(), budget="group")
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(result["budget"]["name"], "group")
        self.assertEqual(self.status()["by_run"], {path.name: 1})
        self.assertEqual(verify(failed), prior)

    async def test_cancelled_attempt_is_not_refunded(self):
        setup = self.setup_budget(2)
        tracked = Tracked()
        running = asyncio.create_task(start(self.root, setup, tracked))
        await asyncio.wait_for(tracked.started.wait(), 5)
        running.cancel()
        path, result = await running
        self.assertEqual(result["status"], "cancelled")
        _, resumed = await resume(path, FakeAdapter())
        self.assertEqual(resumed["status"], "incomplete")
        self.assertEqual(self.status()["reserved"], 2)
        self.assertEqual(diagnose(path)["calls"], 2)
        self.assertEqual(diagnose(path)["attempts"][1]["state"], "cancelled")

    async def test_missing_and_replaced_budget_do_not_allow_resume(self):
        setup = self.setup_budget(3)
        path, partial = await start(self.root, setup, FakeAdapter(), pause_after=1)
        database = location(self.root, "group")
        database.unlink()
        with self.assertRaises((ValueError, sqlite3.Error)):
            await resume(path, FakeAdapter())
        self.assertFalse(database.exists())
        create_budget(self.root, "group", "fake", 3)
        with self.assertRaisesRegex(ValueError, "identity"):
            await resume(path, FakeAdapter())
        self.assertEqual(verify(path), partial)
        self.assertEqual(self.status()["reserved"], 0)
        self.assertEqual(diagnose(path)["calls"], 1)

    def test_local_claim_failure_rolls_back_reservation_in_same_transaction(self):
        setup = self.setup_budget(1)
        run = Run.create(self.root, setup)
        self.addCleanup(run.ledger.close)
        task = Task(id="T1", type="review", inputs=[], dependencies=[], output_schema="schema",
                    deadline_seconds=5, idempotency_key="task-1", attempts=0, state="pending")
        run.ledger.db.execute("""
            CREATE TRIGGER fail_claim BEFORE INSERT ON tasks
            BEGIN SELECT RAISE(ABORT, 'fixture rejects insert'); END
        """)
        with self.assertRaisesRegex(sqlite3.Error, "fixture rejects"):
            run.ledger.claim(task, 1)
        self.assertEqual((task.state, task.attempts), ("pending", 0))
        self.assertEqual(run.ledger.calls, 0)
        self.assertEqual(self.status()["reserved"], 0)
        run.ledger.db.execute("DROP TRIGGER fail_claim")
        run.ledger.claim(task, 1)
        self.assertEqual((task.state, task.attempts), ("running", 1))
        self.assertEqual(self.status()["reserved"], 1)

    def test_create_and_show_never_enable_the_online_backend(self):
        common = ["--workspace", str(self.root)]
        action = ["budget", "create", "demo", "--backend", "codex", "--max-calls", "2", *common]
        with (patch("crux.cli.CodexAdapter", side_effect=AssertionError),
              redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()) as output):
            self.assertEqual(main(action), 0)
            self.assertEqual(parse_json(output.getvalue())["remaining"], 2)
            self.assertEqual(main(action), 2)
            self.assertEqual(main(["budget", "show", "demo", *common]), 0)
            self.assertEqual(main(["ideate", str(EXAMPLE / "research-goal.md"),
                                   "--budget", "demo", *common]), 2)
            self.assertEqual(main(["budget", "show", "../demo", *common]), 2)
        self.assertFalse((self.root / "projects").exists())
        self.assertEqual(budget_status(self.root, "demo")["reserved"], 0)

    def test_competing_cli_processes_can_only_claim_one_remaining_call(self):
        create_budget(self.root, "group", "fake", 1)
        jobs = []
        for n in range(4):
            command = [
                sys.executable, "-X", "utf8", "-m", "crux", "ideate", str(EXAMPLE / "research-goal.md"),
                "--pause-after", "1",
                "--project", f"p{n}", "--budget", "group", "--workspace", str(self.root),
            ]
            jobs.append(subprocess.Popen(
                command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=self.root,
                env=dict(os.environ, PYTHONPATH=str(Path(crux.__file__).parents[1])),
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            ))
        try:
            logs = [job.communicate(timeout=30) for job in jobs]
        finally:
            for job in jobs:
                if job.poll() is None:
                    job.kill()
                    job.communicate()
        self.assertEqual(sorted(job.returncode for job in jobs), [0, 1, 1, 1], logs)
        paths = list(self.root.glob("projects/*/runs/*"))
        self.assertEqual(len(paths), 4)
        self.assertEqual(self.status()["reserved"], 1)
        self.assertEqual(diagnose(*paths)["calls"], 1)
