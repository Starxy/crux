import asyncio
from contextlib import suppress
from pathlib import Path

from ..adapters.base import Adapter
from ..engine import Engine, Halt
from ..files import read_json
from ..ledger import LEASE_SECONDS
from ..storage import Run, RunSpec
from .assessment import assess
from .ideation import ideate
from .report import render


async def start(workspace: Path, spec: RunSpec, adapter: Adapter,
                pause_after: int | None = None) -> tuple[Path, dict]:
    return await run_workflow(Run.create(workspace, spec), adapter, pause_after)


async def resume(path: Path, adapter: Adapter, pause_after: int | None = None) -> tuple[Path, dict]:
    run = Run.reopen(path, adapter.name)
    if isinstance(run, dict):
        return path.resolve(), run
    return await run_workflow(run, adapter, pause_after)


async def retry(path: Path, adapter: Adapter, pause_after: int | None = None, *,
                skip_failed_matches: bool = False, budget: str | None = None) -> tuple[Path, dict]:
    run = Run.retry(path, adapter.name, skip_failed_matches, budget)
    return await run_workflow(run, adapter, pause_after)


async def renew(run: Run) -> None:
    while True:
        await asyncio.sleep(LEASE_SECONDS / 3)
        run.ledger.renew()


async def run_workflow(run: Run, adapter: Adapter, pause_after: int | None) -> tuple[Path, dict]:
    heartbeat = asyncio.create_task(renew(run))
    try:
        return await execute(Engine(run, adapter, pause_after))
    finally:
        heartbeat.cancel()
        try:
            with suppress(asyncio.CancelledError):
                await heartbeat
        finally:
            run.ledger.close()


async def execute(engine: Engine) -> tuple[Path, dict]:
    run = engine.run
    spec = run.spec
    summary = {
        "workflow": spec.workflow, "backend": spec.backend, "agent_mode": spec.config.agent_mode,
        "reviews": [], "decisions": [],
    }
    if "parent.json" in run.hashes:
        summary["parent"] = read_json(run.path / "parent.json")
    if spec.budget:
        summary["budget"] = spec.budget.model_dump()
    try:
        await {"assess": assess, "ideate": ideate, "baseline": ideate}[spec.workflow](engine, summary)
        summary["status"] = "succeeded"
    except Halt as exc:
        summary.update(status=exc.status, reason=str(exc))
    except asyncio.CancelledError:
        summary.update(status="cancelled", reason="用户中断")
    summary["calls"] = engine.calls
    run.finish(summary, render(run, summary))
    return run.path, summary
