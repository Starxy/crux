import asyncio
from pathlib import Path

from ..adapters.base import Adapter
from ..engine import Engine, Halt
from ..storage import Run, RunSpec
from .assessment import assess
from .ideation import ideate
from .report import render


async def start(workspace: Path, spec: RunSpec, adapter: Adapter) -> tuple[Path, dict]:
    run = Run.create(workspace, spec)
    engine = Engine(run, adapter)
    summary = {"workflow": spec.workflow, "backend": spec.backend, "reviews": [], "decisions": []}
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
