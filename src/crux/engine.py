"""Bounded execution. A zero process exit alone never satisfies a job."""

import asyncio
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Generic, TypeVar

from .adapters.base import Adapter, Request, Response
from .budget import BudgetExhausted
from .files import digest, encode, parse_json, read_json
from .models import Record, Task
from .storage import Run, artifact_path, now

T = TypeVar("T", bound=Record)


def remaining(engine: "Engine") -> int:
    # Schedule from the replayed prefix only. The ledger enforces the live cap.
    return engine.run.spec.invocation_limit - sum(engine.completed_attempts.values())


@dataclass
class Job(Generic[T]):
    request: Request
    output: type[T]
    check: Callable[[T], None]
    dependencies: tuple[str, ...] = ()

    def key(self) -> str:
        return digest(encode(self.request.model_dump()) + encode(self.output.model_json_schema())
                      + encode(self.dependencies))


class Halt(Exception):
    """Expected early stop that must appear in the report."""

    def __init__(self, status: str, reason: str):
        super().__init__(reason)
        self.status = status


class Engine:
    def __init__(self, run: Run, adapter: Adapter, pause_after: int | None = None):
        if run.spec.backend != adapter.name:
            raise ValueError("backend does not match the run")
        self.run = run
        self.adapter = adapter
        self.limits = run.spec.config.limits
        self.pause_at = self.calls + pause_after if pause_after else None
        self.completed: dict[str, str] = {}
        self.completed_attempts: dict[str, int] = {}
        self.slots = asyncio.Semaphore(self.limits.max_concurrent_agents)

    @property
    def calls(self) -> int:
        return self.run.ledger.calls

    async def batch(self, jobs: list[Job[T]]) -> list[T]:
        # A failed sibling cannot discard another agent's already started work.
        stopped = asyncio.Event()
        submitted = time.monotonic()

        async def bounded(job):
            async with self.slots:
                if stopped.is_set():
                    return None
                try:
                    return await self.execute(job, queued=time.monotonic() - submitted)
                except Exception:
                    stopped.set()
                    raise

        results = await asyncio.gather(*(bounded(j) for j in jobs), return_exceptions=True)
        for result in results:
            if isinstance(result, BaseException):
                raise result
        return results

    def restore(self, task: Task, job: Job[T]) -> T | None:
        ledger = self.run.ledger
        task.state, task.attempts, ended = ledger.lookup(task)
        prefix = f"tasks/{task.id}/{task.attempts}"
        marker = f"{prefix}/result.json"
        if task.state == "running":
            # Crash between writing the final attempt record and committing its state.
            if marker in self.run.hashes:
                result = parse_json((self.run.path / marker).read_text(encoding="utf-8"))
                if result["idempotency_key"] != task.idempotency_key:
                    raise ValueError(f"unexpected result: {task.id}")
                task.state, ended = result["state"], result["ended_at"]
            else:
                task.state, ended = "cancelled", now()
            ledger.complete(task, ended)
            self.run.event("recovered", task=task.id, state=task.state)
        if task.state == "cancelled" and self.adapter.name != "fake":
            raise Halt("blocked", f"{task.id}: 在线调用结果不明，需人工核对，未重新发送")
        if task.state == "failed":
            raise Halt("failed", f"{task.id}: 已达到重试上限或不可重试")
        if task.state != "succeeded":
            return None
        name = f"{prefix}/response.json"
        if name not in self.run.hashes or marker not in self.run.hashes:
            raise ValueError(f"incomplete task record: {task.id}")
        value = job.output.model_validate(parse_json((self.run.path / name).read_text(encoding="utf-8")))
        job.check(value)
        self.completed[task.id] = ended
        self.completed_attempts[task.id] = task.attempts
        self.run.event("reused", task=task.id, attempt=task.attempts)
        return value

    async def execute(self, job: Job[T], *, queued: float = 0.0) -> T:
        req = job.request
        source = encode(req.model_dump())
        schema = encode(job.output.model_json_schema())
        task = Task(
            id=req.id, type=req.kind, inputs=list(req.data.get("targets", {})),
            dependencies=list(job.dependencies), output_schema="schema.json",
            deadline_seconds=self.limits.per_task_timeout_seconds,
            idempotency_key=job.key(), attempts=0, state="pending",
        )
        if not set(job.dependencies) <= self.completed.keys():
            raise Halt("blocked", f"{task.id}: 前置任务未完成")
        cached = self.restore(task, job)
        if cached is not None:
            return cached
        while True:
            left = self.run.deadline - time.monotonic()
            if left <= 0 or self.calls >= self.run.spec.invocation_limit:
                raise Halt("incomplete", f"{task.id}: 已达时间或调用上限")
            if self.pause_at is not None and self.calls >= self.pause_at:
                raise Halt("paused", f"{task.id}: 到达指定暂停点")
            try:
                self.run.ledger.claim(task, self.run.spec.invocation_limit)
            except BudgetExhausted as exc:
                raise Halt("incomplete", f"{task.id}: 共享预算 {exc} 已用尽，未启动新调用") from exc
            prefix = f"tasks/{task.id}/{task.attempts}"
            self.run.save(f"{prefix}/request.json", source)
            self.run.save(f"{prefix}/schema.json", schema)
            self.run.record(f"{prefix}/task.json", task.model_dump())
            self.run.event("started", task=task.id, attempt=task.attempts)
            start = time.monotonic()
            timestamp = now()
            cancelled = False
            try:
                async with asyncio.timeout(min(self.run.deadline - start, task.deadline_seconds)):
                    result = await self.adapter.invoke(req, workdir=artifact_path(self.run.path, prefix))
            except TimeoutError:
                result = Response(exit_code=None, error="timeout", retryable=True)
            except OSError as exc:
                result = Response(exit_code=None, error=f"unable to execute: {exc}")
            except asyncio.CancelledError:
                result = Response(exit_code=None, error="cancelled")
                cancelled = True

            workdir = self.run.path / prefix
            if (workdir / "prompt.txt").exists():
                self.run.save(f"{prefix}/prompt.txt", (workdir / "prompt.txt").read_bytes())
            timings = {"queue_seconds": queued}
            timing_file = workdir / "timings.json"
            if timing_file.is_file():
                self.run.save(f"{prefix}/timings.json", timing_file.read_bytes())
                timings.update(read_json(timing_file))
            for stream in ("stdout", "stderr"):
                partial = workdir / f"partial.{stream}"
                if partial.is_file():
                    setattr(result, stream, partial.read_bytes())
                    partial.unlink()
            error = result.error
            if result.exit_code != 0:
                error = error or f"exit {result.exit_code}"
            elif not error:
                try:
                    value = job.output.model_validate(parse_json(result.body.decode("utf-8")))
                    job.check(value)
                except (ValueError, RecursionError) as exc:
                    error = f"invalid output: {exc}"[:1000]
                    result.retryable = True
            retry = bool(error and result.retryable and task.attempts <= self.limits.max_retries)
            if cancelled:
                task.state = "cancelled"
            elif error:
                task.state = "retryable_failed" if retry else "failed"
            else:
                task.state = "succeeded"
            self.run.save(f"{prefix}/response.json", result.body)
            self.run.save(f"{prefix}/stdout.jsonl", result.stdout)
            self.run.save(f"{prefix}/stderr.log", result.stderr)
            ended = now()
            self.run.record(f"{prefix}/result.json", {
                **task.model_dump(), "backend": self.adapter.name, "cli_version": self.adapter.version,
                "model": result.model, "session_id": result.session_id, "usage": result.usage,
                "started_at": timestamp, "ended_at": ended, "duration_seconds": time.monotonic() - start,
                "timings": timings,
                "exit_code": result.exit_code, "error": error, "output_sha256": digest(result.body),
            })
            self.run.ledger.complete(task, ended)
            self.run.event(task.state, task=task.id, attempt=task.attempts, error=error)
            if cancelled:
                raise asyncio.CancelledError
            if retry:
                queued = 0.0
                continue
            if error:
                raise Halt("failed", f"{task.id}: {error}")
            self.completed[task.id] = ended
            self.completed_attempts[task.id] = task.attempts
            return value
