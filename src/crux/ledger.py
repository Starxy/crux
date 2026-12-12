"""SQLite coordination for one run. Keep transactions short and outside awaits."""

import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from .budget import Budget, attach, reserve
from .models import Task

LEASE_SECONDS = 30


class Ledger:
    def __init__(self, directory: Path, *, create: bool = False):
        path = (directory / "state.sqlite3").resolve()
        if path.parent != directory.resolve():
            raise ValueError("invalid ledger path")
        if not create and not path.is_file():
            raise ValueError("missing state.sqlite3")
        self.db = sqlite3.connect(path, isolation_level=None, uri=True)
        self.run_id = directory.name
        self.budget: Budget | None = None
        self.owner = uuid4().hex
        self.db.execute("PRAGMA trusted_schema=OFF")
        if create:
            self.db.executescript("""
                CREATE TABLE run (
                    id INTEGER PRIMARY KEY CHECK(id=1), state TEXT NOT NULL,
                    owner TEXT, expires REAL, manifest_hash TEXT
                );
                CREATE TABLE tasks (
                    id TEXT PRIMARY KEY, task_key TEXT UNIQUE NOT NULL,
                    state TEXT NOT NULL, attempts INTEGER NOT NULL, ended_at TEXT
                );
                CREATE TABLE artifacts (name TEXT PRIMARY KEY, sha256 TEXT NOT NULL);
            """)
            self.db.execute("INSERT INTO run VALUES(1,'running',?,?,NULL)", self._lease())

    def bind(self, workspace: Path, budget: Budget) -> None:
        attach(self.db, workspace, budget)
        self.budget = budget

    def _lease(self):
        return self.owner, time.time() + LEASE_SECONDS

    @contextmanager
    def transaction(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise

    def acquire(self) -> str:
        with self.transaction():
            state, owner, expires = self.db.execute("SELECT state,owner,expires FROM run").fetchone()
            if owner and expires > time.time():
                raise ValueError("run already active")
            if state in {"running", "paused", "cancelled"}:
                self.db.execute(
                    "UPDATE run SET state='running',owner=?,expires=?,manifest_hash=NULL", self._lease(),
                )
            return state

    def renew(self) -> None:
        updated = self.db.execute(
            "UPDATE run SET expires=? WHERE owner=?", (time.time() + LEASE_SECONDS, self.owner),
        )
        if not updated.rowcount:
            raise ValueError("run lease lost")

    def close(self) -> None:
        self.db.close()

    def finish(self, status: str, manifest_hash: str) -> None:
        with self.transaction():
            self.renew()
            self.db.execute(
                "UPDATE run SET state=?,manifest_hash=?,owner=NULL,expires=NULL",
                (status, manifest_hash),
            )

    @property
    def manifest_hash(self) -> str | None:
        return self.db.execute("SELECT manifest_hash FROM run").fetchone()[0]

    @property
    def calls(self) -> int:
        return self.db.execute("SELECT coalesce(sum(attempts),0) FROM tasks").fetchone()[0]

    @property
    def artifacts(self) -> dict[str, str]:
        return dict(self.db.execute("SELECT name,sha256 FROM artifacts"))

    def record(self, name: str, sha256: str) -> None:
        with self.transaction():
            self.renew()
            self.db.execute("INSERT INTO artifacts VALUES(?,?)", (name, sha256))

    def lookup(self, task: Task) -> tuple[str, int, str | None]:
        row = self.db.execute(
            "SELECT task_key,state,attempts,ended_at FROM tasks WHERE id=?", (task.id,),
        ).fetchone()
        if not row:
            return "pending", 0, None
        if row[0] != task.idempotency_key:
            raise ValueError(f"task definition changed: {task.id}")
        return row[1], row[2], row[3]

    def inherit(self, result: dict) -> None:
        if result["state"] != "succeeded":
            raise ValueError("only successful task histories can be inherited")
        with self.transaction():
            self.renew()
            self.db.execute(
                "INSERT INTO tasks VALUES(?,?,'succeeded',?,?)",
                (result["id"], result["idempotency_key"], result["attempts"], result["ended_at"]),
            )

    def claim(self, task: Task, limit: int) -> None:
        with self.transaction():
            self.renew()
            state, attempts, _ = self.lookup(task)
            if state not in ("pending", "retryable_failed", "cancelled"):
                raise ValueError(f"cannot claim {task.id}: {state}")
            for dep in task.dependencies:
                if not self.db.execute(
                    "SELECT 1 FROM tasks WHERE id=? AND state='succeeded'", (dep,),
                ).fetchone():
                    raise ValueError(f"unsatisfied dependency: {dep}")
            if self.calls >= limit:
                raise ValueError("invocation limit reached")
            number = attempts + 1
            if self.budget:
                reserve(self.db, self.budget, self.run_id, task.id, number)
            self.db.execute("""
                INSERT INTO tasks VALUES(?,?, 'running', ?,NULL)
                ON CONFLICT(id) DO UPDATE SET state='running', attempts=excluded.attempts, ended_at=NULL
            """, (task.id, task.idempotency_key, number))
        task.attempts, task.state = number, "running"

    def complete(self, task: Task, ended_at: str) -> None:
        with self.transaction():
            self.renew()
            updated = self.db.execute("""
                UPDATE tasks SET state=?,ended_at=?
                WHERE id=? AND task_key=? AND attempts=? AND state='running'
            """, (task.state, ended_at, task.id, task.idempotency_key, task.attempts))
            if not updated.rowcount:
                raise ValueError(f"stale attempt: {task.id}")
