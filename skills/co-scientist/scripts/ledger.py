"""Transactional local queue. Only the coordinator mutates the research record."""
import hashlib
import json
import re
import secrets
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), "duplicate JSON key")
    return obj


def decode(text):
    def invalid(number):
        raise ValueError(f"invalid JSON number {number}")
    return json.loads(text, object_pairs_hook=unique, parse_constant=invalid)


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value):
    return hashlib.sha256(encode(value).encode()).hexdigest()


SCHEMA = """
CREATE TABLE state (id INTEGER PRIMARY KEY CHECK(id=1), data TEXT NOT NULL);
CREATE TABLE jobs (
    id INTEGER PRIMARY KEY, revision INTEGER NOT NULL, name TEXT NOT NULL,
    role TEXT NOT NULL, action TEXT NOT NULL, data TEXT NOT NULL,
    status TEXT NOT NULL, UNIQUE (revision, name)
);
CREATE INDEX jobs_status ON jobs(status);
CREATE TABLE calls (
    id INTEGER PRIMARY KEY, job INTEGER NOT NULL REFERENCES jobs(id),
    ticket TEXT UNIQUE NOT NULL, worker TEXT NOT NULL, started REAL NOT NULL, ended REAL,
    status TEXT NOT NULL, packet TEXT NOT NULL, result TEXT, receipt TEXT, error TEXT
);
CREATE UNIQUE INDEX one_active ON calls(job) WHERE status='running';
CREATE UNIQUE INDEX one_success ON calls(job) WHERE status='done';
CREATE TABLE events (id INTEGER PRIMARY KEY, at REAL NOT NULL, kind TEXT NOT NULL, data TEXT NOT NULL);
CREATE TABLE samples (at_call INTEGER PRIMARY KEY, data TEXT NOT NULL);
"""


JOB_STATES = ("ready", "running", "failed", "unknown", "done", "superseded")


def state_hash(state, jobs):
    """Check local consistency, not authenticity against someone rewriting the whole database."""
    return digest(dict(state=state, jobs=jobs))


def create(folder, config):
    root = Path(folder).resolve()
    limit, workers = config["limit"], config["workers"]
    require(type(limit) is int and limit > 0, "positive call limit required")
    require(type(workers) is int and 1 <= workers <= 32, "workers must be between 1 and 32")
    points = config.get("points", [])
    require(all(type(i) is int and 0 < i <= limit for i in points)
            and points == sorted(set(points)), "checkpoints must increase within the limit")
    state = dict(config=config, integrity_version=1, revision=1, phase="running", paused=False, feedback=[],
                 limit=limit, workers=workers, points=points, issued=0, captured=[])
    root.mkdir(parents=True, exist_ok=False)
    db = sqlite3.connect(root / "research.sqlite3")
    try:
        db.executescript(SCHEMA)
        db.execute("INSERT INTO state VALUES (1, ?)", (encode(state),))
        db.execute("INSERT INTO events(at,kind,data) VALUES (?,?,?)",
                   (time.time(), "created", encode(config)))
        db.execute("INSERT INTO events(at,kind,data) VALUES (?,?,?)",
                   (time.time(), "state_hash", encode(state_hash(state, []))))
        db.commit()
    finally:
        db.close()


@contextmanager
def transaction(folder, *, write=True):
    path = (Path(folder) / "research.sqlite3").resolve(strict=True)
    db = sqlite3.connect(path.as_uri() + ("?mode=rw" if write else "?mode=ro"),
                         uri=True, timeout=15, isolation_level=None)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        tx = Ledger(db)
        yield tx
        if write:
            tx.seal()
            db.execute("UPDATE state SET data=? WHERE id=1", (encode(tx.s),))
        db.commit()
    finally:
        db.close()  # roll back on any exception, including interruption


class Ledger:
    def __init__(self, db):
        self.db = db
        self.s = decode(db.execute("SELECT data FROM state WHERE id=1").fetchone()[0])
        row = db.execute("SELECT data FROM events WHERE kind='state_hash' ORDER BY id DESC LIMIT 1").fetchone()
        self.last_hash = decode(row[0]) if row else None
        if self.last_hash or "integrity_version" in self.s:
            require(self.last_hash == state_hash(self.s, self.jobs(*JOB_STATES)), "ledger state or queue changed")

    def seal(self):
        if "integrity_version" in self.s:
            current = state_hash(self.s, self.jobs(*JOB_STATES))
            if current != self.last_hash:
                self.db.execute("INSERT INTO events(at,kind,data) VALUES (?,?,?)",
                                (time.time(), "state_hash", encode(current)))
                self.last_hash = current

    def event(self, kind, **data):
        self.db.execute("INSERT INTO events(at,kind,data) VALUES (?,?,?)",
                        (time.time(), kind, encode(data)))

    def enqueue(self, role, action, name, **data):
        params = self.s["revision"], name, role, action, encode(data)
        inserted = self.db.execute(
            "INSERT INTO jobs(revision,name,role,action,data,status) VALUES (?,?,?,?,?,'ready') "
            "ON CONFLICT(revision,name) DO NOTHING", params)
        if inserted.rowcount:
            self.event("queued", job=inserted.lastrowid, revision=params[0], name=name,
                       role=role, action=action)
            return inserted.lastrowid
        old = self.db.execute("SELECT id,role,action,data FROM jobs WHERE revision=? AND name=?",
                              params[:2]).fetchone()
        require(tuple(old)[1:] == params[2:], "conflicting job key")
        return old["id"]

    def jobs(self, *statuses):
        marks = ",".join("?" for _ in statuses)
        return [dict(row, data=decode(row["data"])) for row in self.db.execute(
            f"SELECT * FROM jobs WHERE status IN ({marks}) ORDER BY id", statuses)]

    def review_arrived_during(self, job):
        return self.db.execute(
            "SELECT 1 FROM calls live JOIN calls done ON done.ended >= live.started "
            "JOIN jobs j ON j.id=done.job WHERE live.job=? AND live.status='running' "
            "AND done.status='done' AND j.role='reflection' AND j.revision=? LIMIT 1",
            (job, self.s["revision"])).fetchone() is not None

    def running_capacity(self, job):
        row = self.db.execute("SELECT json_extract(packet,'$.inputs.capacity') FROM calls "
                              "WHERE job=? AND status='running'", (job,)).fetchone()
        return row[0]

    def completed_receipt(self, job):
        row = self.db.execute("SELECT receipt FROM calls WHERE job=? AND status='done'", (job,)).fetchone()
        return decode(row[0]) if row and row[0] else {}

    def usage(self):
        row = self.db.execute(
            "SELECT COUNT(*), SUM(ended IS NULL), SUM(CASE WHEN receipt IS NULL OR "
            "json_extract(receipt,'$.tokens') IS NULL THEN 1 ELSE 0 END), "
            "SUM(json_extract(receipt,'$.tokens')) FROM calls").fetchone()
        return dict(calls=row[0], active=row[1] or 0, unmetered=row[2] or 0,
                    reported_tokens=row[3] or 0)

    def status(self):
        s = self.s
        waiting = self.jobs("ready", "running", "failed", "unknown")
        if any(j["status"] in {"unknown", "failed"} for j in waiting):
            reason = "needs_resolution"
        elif s["paused"]:
            reason = "paused"
        elif s["phase"] != "running":
            reason = s["phase"]
        elif s["issued"] >= s["limit"]:
            reason = "limit"
        else:
            reason = "running"
        pending = [{k: j[k] for k in ("id", "name", "role", "status")} for j in waiting]
        for item in pending:
            if item["status"] in {"failed", "unknown"}:
                row = self.db.execute("SELECT error FROM calls WHERE job=? ORDER BY id DESC LIMIT 1",
                                      (item["id"],)).fetchone()
                error = row[0] if row else ""
                if re.fullmatch(r"invalid worker result \([a-z ]+output[.\w\[\]]*\)", error or ""):
                    item["validation"] = error
                elif re.fullmatch(r"Codex CLI exited -?[0-9]{1,10}|TimeoutError|operator marked worker lost|"
                                  r"Codex task error|Codex turn failed|invalid Codex event envelope|"
                                  r"missing final Codex events|invalid JSON answer", error or ""):
                    item["diagnostic"] = error
        return dict(status=reason, revision=s["revision"], limit=s["limit"], workers=s["workers"],
                    mode=s["config"].get("mode"), ablate=s["config"].get("ablate"), change_pending=bool(s.get("change")),
                    usage=self.usage(), captured=s["captured"],
                    pending=pending)

    def capture(self, flow):
        s = self.s
        final = s["phase"] in {"complete", "insufficient"}
        if (s["issued"] in s["points"] or final) and s["issued"] not in s["captured"]:
            if not self.jobs("running", "unknown", "failed"):
                record = dict(revision=s["revision"], usage=self.usage(), **flow.sample(self))
                self.db.execute("INSERT INTO samples VALUES (?,?)", (s["issued"], encode(record)))
                s["captured"].append(s["issued"])
                self.event("checkpoint", calls=s["issued"], sha256=digest(record))

    def claim(self, flow, worker, until=None):
        s = self.s
        self.capture(flow)
        if s["paused"] or s["phase"] != "running" or self.jobs("failed", "unknown"):
            return None
        if s["issued"] >= s["limit"] or (until is not None and s["issued"] >= until):
            return None
        if s["issued"] in s["points"] and s["issued"] not in s["captured"]:
            return None
        active = self.jobs("running")
        if len(active) >= s["workers"]:
            return None
        flow.advance(self)
        if s.get("change") or s["phase"] != "running":
            return None
        ready = self.jobs("ready")
        if not ready:
            require(active or s["phase"] != "running", "scheduler stalled without a decision")
            return None
        job, policy = flow.select(self, ready, active)
        packet = flow.packet(self, job)
        ticket = secrets.token_hex(16)
        self.db.execute("UPDATE jobs SET status='running' WHERE id=?", (job["id"],))
        call = self.db.execute(
            "INSERT INTO calls(job,ticket,worker,started,status,packet) VALUES (?,?,?,?,'running',?)",
            (job["id"], ticket, worker, time.time(), encode(packet))).lastrowid
        s["issued"] += 1
        self.event("dispatch", job=job["id"], call=call, worker=worker, policy=policy,
                   packet_hash=digest(packet), feedback=packet.get("feedback_version", 0))
        return dict(ticket=ticket, call=call, job=job["id"], packet=packet)

    def lookup(self, ticket):
        row = self.db.execute("SELECT * FROM calls WHERE ticket=?", (ticket,)).fetchone()
        require(row is not None, "unknown ticket")
        return row

    def settle(self, call, status, *, result=None, receipt=None, error=None):
        require(call["status"] == "running", "ticket no longer owns this task")
        receipt = receipt or {}
        tokens = receipt.get("tokens")
        require(tokens is None or (type(tokens) is int and 0 <= tokens < 10**12), "invalid usage")
        self.db.execute("UPDATE calls SET status=?,ended=?,result=?,receipt=?,error=? WHERE id=?",
                        (status, time.time(), encode(result), encode(receipt), error, call["id"]))
        self.db.execute("UPDATE jobs SET status=? WHERE id=?", (status, call["job"]))
        self.event("result", call=call["id"], job=call["job"], status=status,
                   result_hash=digest(result), receipt=receipt, error=error)

    def complete(self, flow, ticket, result, receipt=None):
        call = self.lookup(ticket)
        if call["status"] == "done":
            require(encode(result) == call["result"], "different result for a settled ticket")
            return False
        job = self.db.execute("SELECT * FROM jobs WHERE id=?", (call["job"],)).fetchone()
        require(job["revision"] == self.s["revision"], "expired research revision")
        self.settle(call, "done", result=result, receipt=receipt)
        flow.accept(self, dict(job, data=decode(job["data"])), decode(call["packet"]), result)
        self.capture(flow)
        return True

    def fail(self, ticket, error, *, unknown=False, receipt=None, result=None):
        self.settle(self.lookup(ticket), "unknown" if unknown else "failed",
                    error=error, receipt=receipt, result=result)

    def recover(self, job_id):
        row = self.db.execute("SELECT * FROM calls WHERE job=? AND status='running'",
                              (job_id,)).fetchone()
        require(row is not None, "no such running job")
        self.settle(row, "unknown", error="operator marked worker lost")

    def retry(self, job_id, reason):
        require(reason.strip(), "state why a new attempt is safe")
        changed = self.db.execute("UPDATE jobs SET status='ready' WHERE id=? "
                                  "AND status IN ('failed','unknown')", (job_id,))
        require(changed.rowcount, "only failed or unknown tasks can be retried")
        self.event("retry_authorized", job=job_id, reason=reason)

    def pause(self, value=True):
        self.s["paused"] = value
        self.event("pause" if value else "resume")

    def extend(self, amount, points=()):
        require(type(amount) is int and amount > 0, "positive extension required")
        s = self.s
        require(all(type(p) is int and s["issued"] < p <= s["limit"] + amount for p in points),
                "new checkpoints must be in the future, within the extended limit")
        s["limit"] += amount
        s["points"] = sorted({*s["points"], *points, s["limit"]})
        if s["phase"] in {"complete", "insufficient"}:
            s["phase"] = "running"
            s["continued"] = True
        self.event("extension", amount=amount, new_limit=s["limit"], checkpoints=s["points"])

    def snapshot(self):
        calls = []
        for row in self.db.execute("SELECT * FROM calls ORDER BY id"):
            call = dict(row)
            del call["ticket"]
            for field in ("packet", "result", "receipt"):
                call[field] = decode(call[field]) if call[field] else None
            calls.append(call)
        return dict(state=self.s, status=self.status(), calls=calls,
                    jobs=self.jobs(*JOB_STATES),
                    events=[dict(row, data=decode(row["data"])) for row in
                            self.db.execute("SELECT * FROM events ORDER BY id")],
                    samples=[decode(row[0]) for row in
                             self.db.execute("SELECT data FROM samples ORDER BY at_call")])
