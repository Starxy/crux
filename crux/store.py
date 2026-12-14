"""Single-writer SQLite context memory. Workers never own a DB connection."""
import contextlib
import os
import sqlite3
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from .config import no_secrets
from .prompts import catalog
from .providers import Call, Reply, tokens
from .review.contracts import Invalid, compact, digest, parse, require


class Budget(Exception):
    """A new task cannot be reserved with the remaining budget."""


class Busy(Exception):
    """There is a live supervisor for this directory."""


@dataclass(frozen=True)
class Job:
    key: str
    role: str
    kind: str
    data: dict
    ordinal: int


DDL = """
CREATE TABLE context(id INTEGER PRIMARY KEY CHECK(id=1), body TEXT NOT NULL);
CREATE TABLE jobs(ordinal INTEGER PRIMARY KEY, key TEXT UNIQUE NOT NULL,
                  role TEXT NOT NULL, kind TEXT NOT NULL, data TEXT NOT NULL,
                  status TEXT NOT NULL DEFAULT 'queued');
CREATE INDEX ready ON jobs(status, ordinal);
CREATE TABLE attempts(id INTEGER PRIMARY KEY, task TEXT NOT NULL REFERENCES jobs(key),
                      status TEXT NOT NULL, start REAL NOT NULL, end REAL, request TEXT,
                      reserved INTEGER NOT NULL, response TEXT, usage TEXT, error TEXT);
CREATE UNIQUE INDEX one_active ON attempts(task) WHERE status='running';
CREATE TABLE events(id INTEGER PRIMARY KEY, at REAL NOT NULL, kind TEXT NOT NULL,
                    data TEXT NOT NULL, hash TEXT NOT NULL);
PRAGMA user_version=1;
"""


def connect(path):
    con = sqlite3.connect(path, timeout=10, isolation_level=None)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    con.execute("PRAGMA busy_timeout=10000")
    return con


def job(row):
    return Job(row["key"], row["role"], row["kind"], parse(row["data"]), row["ordinal"])


def unpack(row):
    return {k: parse(v) if v is not None and k in {"data", "request", "response", "usage"} else v
            for k, v in dict(row).items()}


def fingerprint(previous, at, kind, data):
    return digest([previous, at, kind, data])


class Store:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.path = self.root / "crux.sqlite3"
        self.lock = None
        self.con = None
        self._new = False

    @classmethod
    def create(cls, root, spec):
        root = Path(root)
        root.mkdir(parents=True, exist_ok=False)
        state = {"spec": spec, "prompts": digest(catalog()), "phase": "ready", "stop": None,
                 "used": {"calls": 0, "tokens": 0, "held": 0, "seconds": 0.0, "searches": 0}}
        with contextlib.closing(connect(root / "crux.sqlite3")) as con:
            con.execute("PRAGMA journal_mode=WAL")
            con.executescript(DDL)
            con.execute("INSERT INTO context VALUES(1,?)", (compact(state),))
        created = cls(root)
        created._new = True
        with created as db, db.transaction():
            db.event("created", spec=digest(spec), prompts=state["prompts"])

    @classmethod
    def snapshot(cls, root):
        with contextlib.closing(cls(root)._open()) as con:
            con.execute("BEGIN")
            state = parse(con.execute("SELECT body FROM context").fetchone()[0])
            return {"state": state, "jobs": [unpack(r) for r in con.execute("SELECT * FROM jobs ORDER BY ordinal")],
                    "attempts": [unpack(r) for r in con.execute("SELECT * FROM attempts ORDER BY id")],
                    "events": [unpack(r) for r in con.execute("SELECT * FROM events ORDER BY id")]}

    def _open(self):
        require(self.path.is_file() and not self.path.is_symlink(), "not a Crux run")
        con = connect(self.path)
        if con.execute("PRAGMA user_version").fetchone()[0] != 1:
            con.close()
            raise Invalid("unknown database version")
        return con

    def __enter__(self):
        require(self.path.is_file(), "not a Crux run")
        self.lock = (self.root / "supervisor.lock").open("a+b")
        try:
            self.lock.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self.lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.lock.close()
            raise Busy("supervisor active") from None
        try:
            self.con = self._open()
            self.state = parse(self.con.execute("SELECT body FROM context").fetchone()[0])
            self.verify()
            # Holding the OS lock proves a previous supervisor is gone, not that
            # a remote service stopped. Never replay such work automatically.
            lost = self.con.execute("SELECT id FROM attempts WHERE status='running'").fetchall()
            if lost or self.state.get("active_since") is not None:
                with self.transaction():
                    for row in lost:
                        self.finish(row[0], "unknown", error="interrupted")
                    self.tick(False)
                    self.state.update(phase="paused", stop="interrupted")
                    self.event("interrupted", attempts=[r[0] for r in lost])
            return self
        except BaseException:
            self.__exit__(None, None, None)
            raise

    def __exit__(self, *args):
        if self.con:
            self.con.close()
        self.lock.close()

    @contextlib.contextmanager
    def transaction(self):
        self.con.execute("BEGIN IMMEDIATE")
        before = self.con.execute("SELECT body FROM context").fetchone()[0]
        try:
            yield
            body = compact(self.state)
            self.con.execute("UPDATE context SET body=? WHERE id=1", (body,))
            self.event("checkpoint", memory=digest(self.state))
            self.con.commit()
        except BaseException:
            self.con.rollback()
            self.state = parse(before)
            raise

    def event(self, kind, **details):
        require(self.con.in_transaction, "event outside a transaction")
        prev = self.con.execute("SELECT hash FROM events ORDER BY id DESC LIMIT 1").fetchone()
        at = time.time()
        h = fingerprint(prev[0] if prev else "", at, kind, details)
        self.con.execute("INSERT INTO events(at,kind,data,hash) VALUES(?,?,?,?)",
                         (at, kind, compact(details), h))

    def tick(self, active=True):
        now = time.time()
        if (last := self.state.get("active_since")) is not None:
            self.state["used"]["seconds"] += max(0, now - last)
        self.state["active_since"] = now if active else None

    def seconds_left(self):
        last = self.state.get("active_since")
        delta = max(0, time.time() - last) if last else 0
        return self.limits()["max_seconds"] - self.state["used"]["seconds"] - delta

    def enqueue(self, key, role, kind, data):
        require(self.con.in_transaction, "enqueue outside a transaction")
        found = self.con.execute("SELECT role,kind,data FROM jobs WHERE key=?", (key,)).fetchone()
        if found:
            require(tuple(found) == (role, kind, compact(data)), "job key reused for a different request")
            return False
        self.con.execute("INSERT INTO jobs(key,role,kind,data) VALUES(?,?,?,?)",
                         (key, role, kind, compact(data)))
        self.event("queued", key=key, role=role, action=kind, payload=digest(data))
        return True

    def pending(self, running=False):
        states = ("queued", "running") if running else ("queued", "queued")
        return [job(r) for r in self.con.execute(
            "SELECT * FROM jobs WHERE status IN (?,?) ORDER BY ordinal", states)]

    def unresolved(self):
        return [r[0] for r in self.con.execute(
            "SELECT key FROM jobs WHERE status IN ('unknown','failed') ORDER BY ordinal")]

    def receipts(self):
        return [unpack(r) for r in self.con.execute("SELECT * FROM attempts ORDER BY id")]

    def limits(self):
        return {**self.state["spec"]["limits"], **self.state.get("extensions", {})}

    def extend(self, values, note):
        """Only an explicit operator command may enlarge a paused standalone budget."""
        no_secrets(note)
        require(self.state["phase"] == "paused" and not self.state["spec"].get("checkpoints"),
                "only paused, standalone runs support budget changes")
        require(isinstance(note,str) and note.strip() and len(note) <= 2000, "explain the budget change")
        before = self.limits()
        keys = {"max_calls","max_tokens","max_seconds","max_searches"}
        require(values and values.keys() <= keys and all(
            type(v) is int and before[k] < v <= 10**10 for k,v in values.items()),
            "specify higher absolute ceilings only")
        require("max_searches" not in values or self.state["spec"]["search"] == "crossref",
                "search is not enabled")
        with self.transaction():
            self.state.setdefault("extensions",{}).update(values)
            self.event("budget_increased", before={k:before[k] for k in values}, values=values, note=note)

    def claim(self, task: Job, call: Call | None, *, search=False, weights=None):
        """Commit reservations before sending even a single byte."""
        with self.transaction():
            changed = self.con.execute("UPDATE jobs SET status='running' WHERE key=? AND status='queued'",
                                       (task.key,)).rowcount
            if not changed:
                return None
            limit, used = self.limits(), self.state["used"]
            if self.seconds_left() <= 0:
                raise Budget("max_seconds")
            reserved = 0
            if call:
                if used["calls"] >= limit["max_calls"]:
                    raise Budget("max_calls")
                reserved = call.reservation()
                if self.state["spec"].get("provider") == "codex":
                    reserved += 24000  # additional, metered CLI harness context
                if used["tokens"] + used["held"] + reserved > limit["max_tokens"]:
                    raise Budget("max_tokens")
                used["calls"] += 1
                used["held"] += reserved
            if search:
                if used["searches"] >= limit["max_searches"]:
                    raise Budget("max_searches")
                used["searches"] += 1
            request = asdict(call) if call else None
            started = time.time()
            ticket = self.con.execute(
                "INSERT INTO attempts(task,status,start,request,reserved) VALUES(?,'running',?,?,?)",
                (task.key, started, compact(request) if request else None, reserved)
            ).lastrowid
            self.event("dispatch", attempt=ticket, key=task.key, reserved=reserved, started=started,
                       request=digest(request), search=search, weights=weights or {})
            return ticket

    def finish(self, ticket, status, reply: Reply | None = None, *, error=None, usage=None):
        require(self.con.in_transaction, "finish outside a transaction")
        require(status in {"done", "failed", "invalid", "unknown"}, "bad terminal status")
        row = self.con.execute("SELECT * FROM attempts WHERE id=? AND status='running'",
                               (ticket,)).fetchone()
        if not row:
            return False
        used = self.state["used"]
        measured = tokens(reply.usage if reply else usage)
        used["held"] -= row["reserved"]
        used["tokens"] += measured.get("total_tokens", row["reserved"])
        response = asdict(reply) if reply else None
        ended = time.time()
        self.con.execute("UPDATE attempts SET status=?,end=?,response=?,error=?,usage=? WHERE id=?",
                         (status, ended, compact(response) if reply else None, error,
                          compact(measured), ticket))
        self.con.execute("UPDATE jobs SET status=? WHERE key=?", (status, row["task"]))
        self.event("result", attempt=ticket, key=row["task"], status=status, response=digest(response),
                   usage=measured, error=error, ended=ended)
        return True

    def previous_call(self, key):
        row = self.con.execute("SELECT request,error FROM attempts WHERE task=? ORDER BY id DESC LIMIT 1",
                               (key,)).fetchone()
        if not row or not row["request"]:
            return None
        request = parse(row["request"])
        request["templates"] = tuple(request["templates"])
        if row["error"] == "output_limit":
            request["max_output"] = max(request["max_output"], min(12000,2*request["max_output"]))
        return Call(**request)

    def prior_attempts(self, key):
        return self.con.execute("SELECT count(*) FROM attempts WHERE task=?", (key,)).fetchone()[0]

    def resolve(self, key, decision, note):
        no_secrets(note)
        require(decision in {"retry", "stop"} and note.strip(), "state retry or stop and explain why")
        with self.transaction():
            require(key in self.unresolved(), "no such unresolved task")
            if decision == "retry":
                require(self.prior_attempts(key) < self.limits().get("max_task_attempts", 3),
                        "attempt limit reached")
                self.con.execute("UPDATE jobs SET status='queued' WHERE key=?", (key,))
                if self.state["phase"] != "running":
                    self.state.update(phase="paused", stop="retry_authorized")
            else:
                self.state.update(phase="stopped", stop="operator_stopped")
            self.event("resolved", key=key, decision=decision, note=note)

    def verify(self):
        """Detect inconsistent/mutated records. This is not a cryptographic signature."""
        prev, events, memory, jobs, dispatch, results = "", 0, None, {}, {}, {}
        extensions = {}
        for row in self.con.execute("SELECT * FROM events ORDER BY id"):
            kind, data = row["kind"], parse(row["data"])
            prev = fingerprint(prev, row["at"], kind, data)
            require(prev == row["hash"], "broken event chain")
            events += 1
            if kind == "created":
                require(data["spec"] == digest(self.state["spec"]) and data["prompts"] == self.state["prompts"],
                        "study inputs changed")
            if kind == "budget_increased":
                original = {**self.state["spec"]["limits"], **extensions}
                require(not self.state["spec"].get("checkpoints") and
                        data["before"] == {k:original[k] for k in data["values"]}, "changed budget history")
                extensions.update(data["values"])
            if kind == "checkpoint":
                memory = data["memory"]
            if kind == "queued":
                jobs[data["key"]] = [data["role"], data["action"], data["payload"], "queued"]
            if kind == "dispatch":
                dispatch[data["attempt"]] = data
                jobs[data["key"]][-1] = "running"
            if kind == "result":
                results[data["attempt"]] = data
                jobs[data["key"]][-1] = data["status"]
            if kind == "resolved" and data["decision"] == "retry":
                jobs[data["key"]][-1] = "queued"
        require((self._new and not events) or memory == digest(self.state), "context checkpoint changed")
        require(self.state["prompts"] == digest(catalog()), "template version mismatch")
        actual = {r["key"]: [r["role"], r["kind"], digest(parse(r["data"])), r["status"]]
                  for r in self.con.execute("SELECT * FROM jobs ORDER BY ordinal")}
        require(jobs == actual and list(jobs) == list(actual), "task queue changed")
        require(extensions == self.state.get("extensions",{}), "unrecorded budget change")
        billed = held = calls = searches = 0
        usage = {"input_tokens":0, "output_tokens":0, "cached_input_tokens":0, "reported_requests":0,
                 "estimated_requests":0, "estimated_tokens":0, "reported_tokens":0}
        for r in self.receipts():
            d = dispatch.pop(r["id"], None)
            require(d and d["key"] == r["task"] and d["request"] == digest(r["request"])
                    and d["reserved"] == r["reserved"] and d.get("started",r["start"]) == r["start"],
                    "attempt changed")
            calls += int(r["request"] is not None)
            searches += int(d["search"])
            if r["status"] == "running":
                require(all(r[k] is None for k in ("end","response","usage","error")), "changed open attempt")
                held += r["reserved"]
                continue
            result = results.pop(r["id"], None)
            require(result and result["key"] == r["task"] and result["status"] == r["status"]
                    and result["response"] == digest(r["response"]) and result["usage"] == r["usage"]
                    and result["error"] == r["error"] and result.get("ended",r["end"]) == r["end"],
                    "receipt changed")
            billed += r["usage"].get("total_tokens", r["reserved"])
            if r["request"]:
                if "total_tokens" in r["usage"]:
                    usage["reported_requests"] += 1
                    usage["reported_tokens"] += r["usage"]["total_tokens"]
                    for key in ("input_tokens","output_tokens","cached_input_tokens"):
                        usage[key] += r["usage"].get(key,0)
                else:
                    usage["estimated_requests"] += 1
                    usage["estimated_tokens"] += r["reserved"]
        require(not dispatch and not results, "missing attempt")
        used = self.state["used"]
        require((billed, held, calls, searches) ==
                (used["tokens"], used["held"], used["calls"], used["searches"]),
                "inconsistent resource ledger")
        return {"events":events, "head":prev, "tasks":len(jobs), "calls":calls, "usage":usage,
                "extensions":extensions}
