"""Bounded execution. A zero process exit alone never satisfies a job."""

import asyncio
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Generic, TypeVar

from .adapters.base import Adapter, Request, Response
from .files import digest, encode, parse_json
from .models import Record, Task
from .storage import Run, now

T = TypeVar("T", bound=Record)


@dataclass
class Job(Generic[T]):
    request: Request
    output: type[T]
    check: Callable[[T], None]
    dependencies: tuple[str, ...] = ()


class Halt(Exception):
    """Expected early stop that must appear in the report."""

    def __init__(self, status: str, reason: str):
        super().__init__(reason)
        self.status = status


class Engine:
    def __init__(self, run: Run, adapter: Adapter):
        if run.spec.backend != adapter.name:
            raise ValueError("backend does not match the run")
        self.run = run
        self.adapter = adapter
        self.limits = run.spec.config.limits
        self.calls = 0
        self.completed: set[str] = set()

    async def batch(self, jobs: list[Job[T]]) -> list[T]:
        return [await self.execute(job) for job in jobs]

    async def execute(self, job: Job[T]) -> T:
        req = job.request
        source = encode(req.model_dump())
        schema = encode(job.output.model_json_schema())
        task = Task(
            id=req.id, type=req.kind, inputs=list(req.data.get("targets", {})),
            dependencies=list(job.dependencies), output_schema="schema.json",
            deadline_seconds=self.limits.per_task_timeout_seconds,
            idempotency_key=digest(source + schema), attempts=0, state="pending",
        )
        if not set(job.dependencies) <= self.completed:
            raise Halt("blocked", f"{task.id}: 前置任务未完成")
        if task.id in self.completed:
            raise Halt("blocked", f"{task.id}: 重复任务")
        while True:
            left = self.run.deadline - time.monotonic()
            if left <= 0 or self.calls >= self.limits.max_agent_invocations:
                raise Halt("incomplete", f"{task.id}: 已达时间或调用上限")
            task.attempts += 1
            task.state = "running"
            self.calls += 1
            prefix = f"tasks/{task.id}/{task.attempts}"
            self.run.save(f"{prefix}/request.json", source)
            self.run.save(f"{prefix}/schema.json", schema)
            self.run.record(f"{prefix}/task.json", task.model_dump())
            self.run.event("started", task=task.id, attempt=task.attempts)
            start = time.monotonic()
            timestamp = now()
            cancelled = False
            try:
                async with asyncio.timeout(min(left, task.deadline_seconds)):
                    result = await self.adapter.invoke(req, workdir=self.run.path / prefix)
            except TimeoutError:
                result = Response(exit_code=None, error="timeout", retryable=True)
            except OSError as exc:
                result = Response(exit_code=None, error=f"unable to execute: {exc}")
            except asyncio.CancelledError:
                result = Response(exit_code=None, error="cancelled")
                cancelled = True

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
            self.run.record(f"{prefix}/result.json", {
                **task.model_dump(), "backend": self.adapter.name, "cli_version": self.adapter.version,
                "model": result.model, "session_id": result.session_id, "usage": result.usage,
                "started_at": timestamp, "ended_at": now(), "duration_seconds": time.monotonic() - start,
                "exit_code": result.exit_code, "error": error, "output_sha256": digest(result.body),
            })
            self.run.event(task.state, task=task.id, attempt=task.attempts, error=error)
            if cancelled:
                raise asyncio.CancelledError
            if retry:
                continue
            if error:
                raise Halt("failed", f"{task.id}: {error}")
            self.completed.add(task.id)
            return value
