"""Offline accounting for verified runs, including failed ancestors."""

from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .files import digest, parse_json
from .storage import RunSpec, artifact_path, verify

TIMINGS = ("queue_seconds", "spawn_seconds", "first_stdout_seconds", "first_stderr_seconds",
           "interrupted_seconds", "process_end_seconds")


@dataclass
class Attempt:
    run_id: str
    task: str
    number: int
    started_at: str
    result: dict | None
    stdout: Path | None


@dataclass
class History:
    runs: list[dict]
    attempts: list[Attempt]

    def metrics(self) -> dict:
        results = [attempt.result for attempt in self.attempts if attempt.result is not None]
        usage = Counter()
        for result in results:
            usage.update(result["usage"])
        return {
            "calls": len(self.attempts),
            "wall_seconds": round(sum(run["wall_seconds"] for run in self.runs), 2),
            "missing_results": len(self.attempts) - len(results),
            "failed_attempts": sum(t["state"] != "succeeded" for t in results),
            "usage": dict(usage), "usage_reports": sum(bool(t["usage"]) for t in results),
            "models_reported": sorted({t["model"] for t in results if t["model"]}),
            "cli_versions": sorted({t["cli_version"] for t in results}),
        }

    def totals(self) -> dict:
        metrics = self.metrics()
        calls = Counter()
        for run in self.runs:
            calls[run["backend"]] += run["calls"]
        return {
            **metrics, "calls_by_backend": dict(calls),
            "succeeded_attempts": metrics["calls"] - metrics["failed_attempts"] - metrics["missing_results"],
            "timeouts": sum((t.result or {}).get("error") == "timeout" for t in self.attempts),
            "missing_usage": metrics["calls"] - metrics["usage_reports"],
        }


def history(path: Path, summary: dict) -> History:
    """Walk from a verified snapshot to its parents. Only starts count as calls."""
    path = path.resolve()
    visited = set()
    runs, batches = [], []
    while True:
        if path in visited:
            raise ValueError("cyclic run history")
        visited.add(path)
        raw = (path / "manifest.json").read_bytes()
        manifest = parse_json(raw.decode())
        spec = RunSpec.model_validate(parse_json((path / "run.json").read_text("utf-8")))
        events = [parse_json(line) for line in (path / "events.jsonl").read_text("utf-8").splitlines()]
        if not events or events[0]["event"] != "created" or events[-1]["event"] != "stopped":
            raise ValueError("incomplete run timeline")
        elapsed = (datetime.fromisoformat(events[-1]["time"])
                   - datetime.fromisoformat(events[0]["time"])).total_seconds()
        batch, seen, reused = [], set(), set()
        for event in events:
            if event["event"] == "reused":
                reused.add(event["task"])
            if event["event"] != "started":
                continue
            task, number = event["task"], event["attempt"]
            if (task, number) in seen:
                raise ValueError("duplicate attempt start")
            seen.add((task, number))
            prefix = f"tasks/{task}/{number}/"
            name = prefix + "result.json"
            result = None
            if name in manifest:
                result = parse_json(artifact_path(path, name).read_text("utf-8"))
                if (result["id"], result["attempts"]) != (task, number):
                    raise ValueError("attempt does not match recorded start")
            log = prefix + "stdout.jsonl"
            batch.append(Attempt(path.name, task, number, event["time"], result,
                                 artifact_path(path, log) if log in manifest else None))
        batches.append(batch)
        parent = summary.get("parent")
        runs.append({
            "run_id": path.name, "status": summary["status"], "wall_seconds": elapsed,
            "manifest_sha256": digest(raw), "started_at": events[0]["time"],
            "backend": spec.backend, "workflow": spec.workflow, "agent_mode": spec.config.agent_mode,
            "budget": spec.budget.model_dump() if spec.budget else None,
            "reason": summary.get("reason"), "parent_run_id": parent["run_id"] if parent else None,
            "calls": len(batch), "slots": summary["calls"], "reused_tasks": sorted(reused),
            "inherited_slots": parent["inherited_calls"] if parent else 0,
        })
        if not parent:
            break
        if not parent["run_id"].isalnum():
            raise ValueError("invalid parent run ID")
        path = artifact_path(path.parent, parent["run_id"])
        summary = verify(path)
        if digest((path / "manifest.json").read_bytes()) != parent["manifest_sha256"]:
            raise ValueError("parent manifest changed")
    return History(runs[::-1], [item for batch in reversed(batches) for item in batch])


def combined_history(paths: list[Path]) -> History:
    """Include each original run once even when retries share ancestors."""
    runs, fingerprints, attempts = {}, {}, []
    for path in dict.fromkeys(paths):
        trace = history(path, verify(path))
        added = set()
        for run in trace.runs:
            rid, sha = run["run_id"], run["manifest_sha256"]
            if rid in runs and runs[rid]["manifest_sha256"] != sha:
                raise ValueError("conflicting manifests for the same run ID")
            if sha in fingerprints and fingerprints[sha] != rid:
                raise ValueError("same run snapshot under different IDs")
            if rid not in runs:
                runs[rid] = run
                fingerprints[sha] = rid
                added.add(rid)
        attempts.extend(t for t in trace.attempts if t.run_id in added)
    return History(sorted(runs.values(), key=lambda r: r["started_at"]),
                   sorted(attempts, key=lambda t: t.started_at))


def last_event(log: Path | None) -> str | None:
    """A killed process can leave a partial line. Never print the event payload."""
    if log is None:
        return None
    with log.open("rb") as stream:
        last = None
        for line in stream:
            try:
                event = parse_json(line.decode())
            except (ValueError, RecursionError):
                continue
            if isinstance(event, dict) and isinstance(event.get("type"), str):
                last = event["type"]
        return last


def failure_stage(result: dict, event: str | None) -> str | None:
    if not result:
        return "missing_result"
    if result["state"] == "succeeded":
        return None
    error = result.get("error") or ""
    if error.startswith("invalid output:"):
        return "output_validation"
    if error.startswith(("unable to execute:", "local prerequisite failed:")):
        return "launch"
    if error in ("timeout", "cancelled"):
        if event == "turn.completed":
            return "after_turn_completed"
        if event:
            return "after_cli_event"
        timings = result.get("timings", {})
        if "first_stdout_seconds" in timings:
            return "after_stdout"
        if "spawn_seconds" in timings:
            return "before_stdout"
        return "unknown"
    if result.get("exit_code") not in (None, 0):
        return "process_exit"
    return "adapter"


def describe(attempt: Attempt) -> dict:
    result = attempt.result or {}
    event = last_event(attempt.stdout)
    timings = {key: result.get("timings", {}).get(key) for key in TIMINGS}
    end, interrupted = timings["process_end_seconds"], timings["interrupted_seconds"]
    timings["cleanup_seconds"] = end - interrupted if None not in (end, interrupted) else None
    return {
        "run_id": attempt.run_id, "task": attempt.task, "attempt": attempt.number,
        "started_at": attempt.started_at,
        "state": result.get("state", "unknown"), "error": result.get("error"),
        "failure_stage": failure_stage(result, event), "last_cli_event": event,
        "duration_seconds": result.get("duration_seconds"), "timings": timings,
        "exit_code": result.get("exit_code"), "usage": result.get("usage") or None,
    }


def diagnose(path: Path, *others: Path) -> dict:
    paths = [p.resolve() for p in (path, *others)]
    trace = combined_history(paths)
    ids = {p.name for p in paths}
    selected = History([run for run in trace.runs if run["run_id"] in ids],
                       [t for t in trace.attempts if t.run_id in ids])
    fields = ("run_id", "backend", "agent_mode", "workflow", "status", "reason")
    details = {k: selected.runs[0][k] for k in fields} if len(ids) == 1 else {}
    return {
        **details, **trace.totals(), "selected_only": selected.totals(),
        "runs": [dict(run, selected=run["run_id"] in ids) for run in trace.runs],
        "attempts": [describe(attempt) for attempt in trace.attempts],
        "limitations": [
            "总计包含前序运行，共同前序只计一次。selected_only 只统计选定目录实际启动的尝试。",
            "耗时为各运行耗时之和，包含暂停。并行运行的重叠时间会分别累计。",
            "用量只统计已报告值。空值表示没有记录，或该步骤不适用。",
            "事件和时间只反映本地观测。首次输出不代表模型开始作答，无法据此推断服务端原因。",
        ],
    }
