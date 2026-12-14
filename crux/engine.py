"""Asynchronous workers; one supervisor owns all writes and logical transitions."""
import asyncio
from dataclasses import replace

from . import checkpoints, evidence, supervisor
from .baseline import Single
from .config import no_secrets
from .providers import Codex, OpenAI, ProviderError, Reply, check
from .review.contracts import Invalid, require
from .science import Research
from .store import Budget, Store

TERMINAL = {"completed", "insufficient", "stopped"}


async def _invoke(model, job, call, ctx, timeout):
    if job.kind == "search":
        return await evidence.search(job.data["query"], ctx.limits["max_sources"], timeout)
    if call is None:
        return Reply({})
    async with asyncio.timeout(timeout):
        return await model.complete(call)


def _commit(flow, ticket, job, call, result):
    db = flow.db
    try:
        no_secrets(result.answer)
    except Invalid:
        with db.transaction():
            db.finish(ticket, "failed", error="possible_secret", usage=result.usage)
        return "possible_secret"
    try:
        with db.transaction():
            if call:
                check(call.schema, result.answer)
            if db.finish(ticket, "done", result):
                flow.apply(job, result.answer)
    except Invalid:
        # Roll back every partial mutation and keep the failed output for diagnosis.
        with db.transaction():
            db.finish(ticket, "failed", result, error="invalid_output")
        return "invalid_output"
    return None


async def _collect(flow, item, future):
    ticket, job, call = item
    try:
        result = future.result()
    except (ProviderError, TimeoutError, asyncio.CancelledError) as error:
        if not isinstance(error, ProviderError):
            error = ProviderError("deadline_or_interrupt", uncertain=True)
        with flow.db.transaction():
            flow.db.finish(ticket, "unknown" if error.uncertain else "failed",
                           error=error.category, usage=error.usage)
        if (error.category == "output_limit" and not error.uncertain
                and flow.db.prior_attempts(job.key) < flow.limits["max_task_attempts"]):
            flow.db.resolve(job.key, "retry", "Provider reported max_output_tokens, increase the ceiling.")
            return None
        return error.category
    return _commit(flow, ticket, job, call, result)


async def _drive(ctx, model, steps, progress):
    db = ctx.db
    active = {}
    sent, stopping = 0, None
    try:
        while ctx.s["phase"] == "running" or active:
            if db.seconds_left() <= 0:
                stopping = "max_seconds"
            if steps is not None and sent >= steps:
                stopping = stopping or "step_limit"
            if (db.root / "PAUSE").is_file():
                stopping = stopping or "operator_pause"
            blocked = None
            if not stopping and ctx.s["phase"] == "running":
                with db.transaction():
                    db.tick()
                    if not active:
                        checkpoints.capture(db)
                    if isinstance(ctx, Single):
                        ctx.refill()
                    else:
                        supervisor.refill(ctx)
                if ctx.s["phase"] != "running":
                    break
                ready = db.pending()
                while (ready and len(active) < ctx.limits["workers"]
                       and not checkpoints.reached(ctx.s)):
                    if steps is not None and sent >= steps:
                        stopping = "step_limit"
                        break
                    ordered, weights = supervisor.prioritize(ctx, ready, [v[1] for v in active.values()])
                    task = ordered[0]
                    ready.remove(task)
                    call = ctx.request(task)
                    if call and (previous := db.prior_attempts(task.key)):
                        call = replace(call, max_output=min(12000, call.max_output * 2**previous))
                    try:
                        ticket = db.claim(task, call, search=task.kind == "search", weights=weights)
                    except Budget as exc:
                        blocked = str(exc)
                        continue
                    require(ticket is not None, "task is already running")
                    sent += 1
                    timeout = max(0.05, min(ctx.limits["timeout"], db.seconds_left()))
                    worker = asyncio.create_task(_invoke(model, task, call, ctx, timeout))
                    active[worker] = ticket, task, call
            if not active:
                stopping = stopping or blocked
                require(stopping is not None, "scheduler made no progress")
                break
            done, _ = await asyncio.wait(active, timeout=max(0, db.seconds_left()),
                                         return_when=asyncio.FIRST_COMPLETED)
            if not done:
                stopping = "max_seconds"
                for f in active:
                    f.cancel()
                done, _ = await asyncio.wait(active)
            for future in sorted(done, key=lambda f: active[f][0]):
                item = active.pop(future)
                error = await _collect(ctx, item, future)
                if error:
                    stopping = error
                if progress:
                    progress(item[1].key, ctx.s, error)
    finally:
        for f in active:
            f.cancel()
        if active:
            await asyncio.gather(*active, return_exceptions=True)
        with db.transaction():
            for ticket, _, _ in active.values():
                db.finish(ticket, "unknown", error="cancelled")
            db.tick(False)
            if not db.unresolved():
                checkpoints.capture(db)
            if ctx.s["phase"] == "running":
                ctx.s.update(phase="paused", stop=stopping or "interrupted")
            db.event("halt", phase=ctx.s["phase"], reason=ctx.s.get("stop"))
    return ctx.s


async def execute(root, model, *, steps=None, progress=None):
    """Start or continue a run. No implicit network/provider selection."""
    with Store(root) as db:
        if db.state["phase"] in TERMINAL or db.unresolved():
            return db.state
        provider = db.state["spec"]["provider"]
        require((provider == "openai" and isinstance(model, OpenAI)) or
                (provider == "codex" and isinstance(model, Codex)
                 and model.model == db.state["spec"]["codex_model"]) or
                (provider == "fixture" and not isinstance(model, (OpenAI, Codex))),
                "run provider mismatch")
        require(steps is None or steps > 0, "steps must be positive")
        flow = Single(db) if db.state["spec"]["mode"] == "single" else Research(db)
        with db.transaction():
            db.tick()
            db.state.update(phase="running", stop=None)
            flow.initialize()
            db.event("started", provider=provider, steps=steps)
        return await _drive(flow, model, steps, progress)
