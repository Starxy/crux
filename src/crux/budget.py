"""Optional workspace-wide invocation limits, independent of per-run limits."""

import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Literal
from uuid import uuid4

from pydantic import Field, TypeAdapter

from .models import Identifier, Record


class Budget(Record):
    name: Identifier
    id: Identifier
    backend: Literal["fake", "codex"]
    max_calls: int = Field(gt=0, le=2**63 - 1)


class BudgetExhausted(Exception):
    """There is no slot left for another attempt."""


def location(workspace: Path, name: str) -> Path:
    name = TypeAdapter(Identifier).validate_python(name)
    path = workspace.resolve() / "budgets" / f"{name}.sqlite3"
    if path.resolve() != path:
        raise ValueError("invalid budget path")
    return path


def create_budget(workspace: Path, name: str, backend: str, max_calls: int) -> Budget:
    budget = Budget(name=name, id=uuid4().hex, backend=backend, max_calls=max_calls)
    path = location(workspace, budget.name)
    path.parent.mkdir(parents=True, exist_ok=True)
    # Never grant more slots by reopening or truncating a previous budget.
    path.touch(exist_ok=False)
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
            BEGIN IMMEDIATE;
            CREATE TABLE settings (
                id INTEGER PRIMARY KEY CHECK(id=1), data TEXT NOT NULL
            );
            CREATE TABLE reservations (
                run_id TEXT NOT NULL, task TEXT NOT NULL, attempt INTEGER NOT NULL,
                claimed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY(run_id, task, attempt)
            );
        """)
        db.execute("INSERT INTO settings VALUES (1, ?)", (budget.model_dump_json(),))
        db.commit()
    return budget


def budget_status(workspace: Path, name: str) -> dict:
    path = location(workspace, name)
    if not path.is_file():
        raise ValueError(f"missing budget: {name}")
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("BEGIN")
        row = db.execute("SELECT data FROM settings WHERE id=1").fetchone()
        if row is None:
            raise ValueError("missing budget settings")
        budget = Budget.model_validate_json(row[0])
        if budget.name != name:
            raise ValueError("budget name changed")
        counts = dict(db.execute("SELECT run_id,count(*) FROM reservations GROUP BY run_id"))
    reserved = sum(counts.values())
    return {
        "budget": budget.model_dump(), "reserved": reserved,
        "remaining": budget.max_calls - reserved, "by_run": counts,
    }


def load_budget(workspace: Path, name: str, backend: str) -> Budget:
    budget = Budget.model_validate(budget_status(workspace, name)["budget"])
    if budget.backend != backend:
        raise ValueError("budget requires a matching explicit backend")
    return budget


def attach(db: sqlite3.Connection, workspace: Path, budget: Budget) -> None:
    path = location(workspace, budget.name)
    # A missing or replaced file must never silently reset a previously bound limit.
    db.execute("ATTACH DATABASE ? AS shared", (path.as_uri() + "?mode=rw",))
    row = db.execute("SELECT data FROM shared.settings WHERE id=1").fetchone()
    if row is None or Budget.model_validate_json(row[0]) != budget:
        raise ValueError("shared budget identity or limit changed")


def reserve(db: sqlite3.Connection, budget: Budget, run_id: str, task: str, attempt: int) -> None:
    """Called inside Ledger.claim's BEGIN IMMEDIATE transaction across both databases."""
    claimed = db.execute("""
        INSERT INTO shared.reservations(run_id, task, attempt)
        SELECT ?, ?, ? WHERE (SELECT count(*) FROM shared.reservations) < ?
    """, (run_id, task, attempt, budget.max_calls))
    if claimed.rowcount != 1:
        raise BudgetExhausted(budget.name)
