"""Rebuild a successful workflow from saved model outputs. No calls or ledger claims."""

from pathlib import Path

from ..engine import Job
from ..files import digest, encode, parse_json, read_json
from ..storage import RunSpec, verify
from .supervisor import explore, initial_state


class ReadOnlyRun:
    def __init__(self, path: Path):
        self.path = path
        self.hashes = parse_json((path / "manifest.json").read_text("utf-8"))
        self.spec = RunSpec.model_validate(self.read("run.json"))

    def read(self, name: str):
        if name not in self.hashes:
            raise ValueError(f"missing replay input: {name}")
        return parse_json((self.path / name).read_text("utf-8"))

    def record(self, name: str, data: dict):
        if digest(encode(data)) != self.hashes.get(name):
            raise ValueError(f"replay differs: {name}")


class Replay:
    def __init__(self, run: ReadOnlyRun):
        self.run = run
        self.completed = {}
        self.completed_attempts = {}
        self.results = {}
        for name in sorted(run.hashes):
            if name.startswith("tasks/") and name.endswith("/result.json"):
                result = read_json(run.path / name)
                if result["state"] == "succeeded":
                    key = result["id"]
                    if key in self.results or name != f'tasks/{key}/{result["attempts"]}/result.json':
                        raise ValueError("ambiguous task history")
                    self.results[key] = result

    async def execute(self, job: Job):
        key = job.request.id
        result = self.results.get(key)
        if (not result or result["idempotency_key"] != job.key() or key in self.completed
                or not set(job.dependencies) <= self.completed.keys()):
            raise ValueError(f"missing or changed task on replay: {key}")
        prefix = f'tasks/{key}/{result["attempts"]}'
        self.run.record(f"{prefix}/request.json", job.request.model_dump())
        self.run.record(f"{prefix}/schema.json", job.output.model_json_schema())
        if result["output_sha256"] != self.run.hashes.get(f"{prefix}/response.json"):
            raise ValueError(f"unexpected output digest: {key}")
        answer = job.output.model_validate(self.run.read(f"{prefix}/response.json"))
        job.check(answer)
        self.completed[key] = result["ended_at"]
        self.completed_attempts[key] = result["attempts"]
        return answer

    async def batch(self, jobs: list[Job]):
        return [await self.execute(job) for job in jobs]


async def replay_run(path: Path) -> dict:
    path = path.resolve()
    result = verify(path)
    if result["status"] != "succeeded":
        raise ValueError("replay requires a completed workflow")
    run = ReadOnlyRun(path)
    spec = run.spec
    replay = Replay(run)
    summary = initial_state(spec)
    if "parent.json" in run.hashes:
        summary["parent"] = run.read("parent.json")
    await explore(replay, summary)
    if replay.completed.keys() != replay.results.keys():
        raise ValueError("replay did not use all successful results")
    summary.update(status="succeeded", calls=sum(replay.completed_attempts.values()))
    if summary != result:
        raise ValueError("saved summary differs from replay with this version")
    return {"replayed": True, "workflow": spec.workflow, "backend": spec.backend,
            "recorded_calls": result["calls"], "new_calls": 0, "matches": len(result.get("matches", [])),
            "debates": len(result.get("debates", [])), "stop": result.get("stop")}
