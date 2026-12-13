"""One immutable, replayable record and an exclusive reservation per approved phase."""

import platform
import sys
from collections import Counter
from collections.abc import Callable
from pathlib import Path

from ..bundles import load, publish, snapshot
from ..files import digest, encode, read_bytes
from ..storage import now
from . import trials
from .policy import Approval, Case


def exclusive(path: Path, data: bytes):
    if path.resolve() != path:
        raise ValueError("refuse a linked reservation")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(data)
        stream.flush()


def environment() -> dict:
    return {"python": sys.version, "implementation": sys.implementation.name,
            "platform": sys.platform, "machine": platform.machine(), "flags": ["-I", "-S", "-B"]}


def initial(case: Case, approval: dict):
    root = {"scope": case.scope, "approval": approval, "environment": environment()}
    return {"snapshot.json": encode(root), "lock.json": encode(case.locked), **case.code, **case.files}


class Session:
    def __init__(self, case: Case, authorization: dict | None, start: bool = False):
        self.case = case
        self.counts = Counter()
        self.results = {}
        self.trials = {}
        self.captures = {}
        self.path = case.path
        self.authorized = authorization is not None
        if start:
            if not authorization:
                raise ValueError("approval required")
            publish(case.path, initial(case, authorization))
        files, self.previous = load(case.path)
        stamp = snapshot(files).get("approval")
        if not isinstance(stamp, dict):
            raise ValueError("invalid approval record")
        if stamp.get("kind") == "attestation":
            approved = case.attest(Approval.model_validate({k: v for k, v in stamp.items() if k != "kind"}))
        else:
            approved = case.authorize(None, True)
        if authorization is not None and approved != authorization:
            raise ValueError("different approval from the baseline")
        if files != initial(case, approved):
            raise ValueError("experiment inputs, code, environment or approval changed")
        self.approval = approved

    def guard_holdout(self, name: str, reservation: bytes, launch: bool) -> None:
        if name != "final":
            return
        data = sorted((r.x, r.z, r.y) for r in (self.case.rows[key] for key in self.case.split.test))
        path = self.path.parents[1] / "holdouts" / (digest(encode(data)) + ".json")
        if launch:
            exclusive(path, reservation)
        if path.resolve() != path or read_bytes(path) != reservation:
            raise ValueError("final test reservation does not match this selection")

    def step(self, name: str, requests: list[trials.Trial], decide: Callable, launch: bool) -> dict:
        if launch and not self.authorized:
            raise ValueError("read-only verification cannot launch trials")
        folder = self.path / name
        claim = self.path / f"{name}.claim.json"
        if folder.resolve() != folder or claim.resolve() != claim:
            raise ValueError("refuse linked experiment phase")
        for trial in requests:
            key = (trial.space, trial.k)
            self.counts[key] += 1
            if self.counts[key] > self.case.plan.budget.trials_per_method:
                raise ValueError("trial budget exceeded")
            if (trial.dataset == "full") != (name in {"final", "audit"}):
                raise ValueError("illegal use of final test")
        intent = {"phase": name, "previous": self.previous, "scope_sha256": digest(encode(self.case.scope)),
                  "requests": [r.model_dump() for r in requests]}
        reservation = encode(intent)
        if launch:
            if folder.exists():
                raise ValueError("phase already completed")
            # A crash after reservation cannot grant a second look at the held-out labels.
            exclusive(claim, reservation)
            self.guard_holdout(name, reservation, True)
            created = now()
            logs = [trials.capture(self.case, trial) for trial in requests]
        else:
            if read_bytes(claim) != reservation:
                raise ValueError("phase reservation does not match the approved inputs")
            self.guard_holdout(name, reservation, False)
            saved, self.previous = load(folder)
            stored = snapshot(saved)
            if not isinstance(stored.get("logs"), list) or not isinstance(stored.get("created"), str):
                raise ValueError("invalid trial history")
            created = stored["created"]
            logs = [trials.Capture.model_validate(row) for row in stored["logs"]]
        rows = [trials.interpret(self.case, trial, log)
                for trial, log in zip(requests, logs, strict=True)]
        self.trials[name], self.captures[name] = rows, logs
        self.results[name] = result = decide(rows)
        data = {"snapshot.json": encode({**intent, "created": created, "logs": [r.model_dump() for r in logs]}),
                "trials.json": encode(rows), "result.json": encode(result)}
        if launch:
            self.previous = publish(folder, data)
        elif data != saved:
            raise ValueError(f"{name} results differ from saved trial outputs")
        return result
