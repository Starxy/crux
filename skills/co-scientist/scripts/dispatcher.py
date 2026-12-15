"""Bounded worker pool. Commit each completion before looking for the next job."""
import asyncio

from ledger import require, transaction


class WorkerError(Exception):
    def __init__(self, message, *, unknown=False, receipt=None):
        super().__init__(message)
        self.unknown = unknown
        self.receipt = receipt


async def perform(folder, flow, worker, item, timeout):
    ticket, receipt, result = item["ticket"], None, None
    try:
        result, receipt = await asyncio.wait_for(worker.complete(item["packet"]), timeout)
        with transaction(folder) as tx:
            tx.complete(flow, ticket, result, receipt)
        return
    except WorkerError as exc:
        category, unknown, receipt = str(exc), exc.unknown, exc.receipt
    except asyncio.CancelledError:
        with transaction(folder) as tx:
            tx.fail(ticket, "cancelled", unknown=True)
        raise
    except (ValueError, TypeError, KeyError) as exc:
        # Do not persist raw stderr, process environment or response excerpts in errors.
        category, unknown = f"invalid worker result ({type(exc).__name__})", False
        if result is not None and "schema" in item["packet"]:
            # Revalidate against our own schema. Only its closed field paths appear in errors.
            from protocol import validate
            try:
                validate(item["packet"]["schema"], result)
            except ValueError as field:
                category = f"invalid worker result ({field})"
    except Exception as exc:
        category, unknown = type(exc).__name__, True
    with transaction(folder) as tx:
        tx.fail(ticket, category, unknown=unknown, receipt=receipt, result=result)


async def drive(folder, flow, worker, *, until=None, timeout=300, progress=None):
    require(timeout > 0, "worker timeout must be positive")
    active = {}
    try:
        while True:
            with transaction(folder) as tx:
                item = tx.claim(flow, worker.name, until)
            if item:
                task = asyncio.create_task(perform(folder, flow, worker, item, timeout))
                active[task] = item
                continue
            if not active:
                break
            done, _ = await asyncio.wait(active, return_when=asyncio.FIRST_COMPLETED)
            for task in sorted(done, key=lambda t: active[t]["call"]):
                item = active.pop(task)
                task.result()
                if progress:
                    progress(item)
    finally:
        for task in active:
            task.cancel()
        if active:
            await asyncio.gather(*active, return_exceptions=True)
            with transaction(folder) as tx:
                for item in active.values():
                    if tx.lookup(item["ticket"])["status"] == "running":
                        tx.fail(item["ticket"], "driver interrupted", unknown=True)
    with transaction(folder, write=False) as tx:
        state = tx.status()
        if until is not None and tx.s["issued"] >= until and state["status"] == "running":
            state["stopped_at"] = until
        return state
