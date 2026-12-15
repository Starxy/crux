"""Runtime invariants using a fake protocol with no language model."""
import asyncio
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/co-scientist/scripts"
sys.path.insert(0, str(SCRIPTS))
from dispatcher import drive
from ledger import create, transaction


class Handoff:
    def advance(self, tx):
        if not tx.s["issued"]:
            tx.enqueue("generation", "create", "slow")
            tx.enqueue("generation", "create", "fast")
        elif not tx.jobs("running", "ready"):
            tx.s["phase"] = "complete"

    def select(self, tx, ready, active):
        return ready[0], {"backlog": len(ready)}

    def packet(self, tx, job):
        return {"name": job["name"]}

    def accept(self, tx, job, packet, answer):
        if job["name"] == "fast":
            tx.enqueue("reflection", "screen", "review")
        if answer == "bad":
            raise ValueError("rejected")
        tx.s.setdefault("order", []).append(packet["name"])

    def sample(self, tx):
        return {"order": tx.s.get("order", [])}


class Delayed:
    name = "simulation"

    def __init__(self):
        self.release = asyncio.Event()

    async def complete(self, packet):
        if packet["name"] == "slow":
            await asyncio.wait_for(self.release.wait(), 2)
        if packet["name"] == "review":
            self.release.set()
        return "ok", {"tokens": 4}


class QueueTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.folder = Path(work.name) / "run"
        self.flow = Handoff()

    def test_finish_a_review_while_the_other_generator_is_still_waiting(self):
        create(self.folder, dict(workers=2, limit=4))
        result = asyncio.run(drive(self.folder, self.flow, Delayed()))
        self.assertEqual(result["status"], "complete")
        with transaction(self.folder, write=False) as tx:
            self.assertEqual(tx.s["order"], ["fast", "review", "slow"])
            self.assertEqual(tx.usage()["reported_tokens"], 12)

    def test_lost_ticket_is_never_reissued_or_refunded_without_a_decision(self):
        create(self.folder, dict(workers=1, limit=1, points=[1]))
        with transaction(self.folder) as tx:
            item = tx.claim(self.flow, "host")
        with transaction(self.folder) as tx:
            self.assertIsNone(tx.claim(self.flow, "other"))
            tx.recover(item["job"])
            tx.extend(2)
            self.assertIsNone(tx.claim(self.flow, "other"))
            tx.retry(item["job"], "old worker exited")
            new = tx.claim(self.flow, "other")
            self.assertEqual(item["job"], new["job"])
            self.assertNotEqual(item["ticket"], new["ticket"])
            self.assertEqual(tx.usage()["calls"], 2)
            self.assertEqual(tx.usage()["unmetered"], 2)
            self.assertEqual(tx.snapshot()["samples"][0]["order"], [])
            self.assertEqual(tx.snapshot()["samples"][0]["usage"]["unmetered"], 1)
        with self.assertRaises(ValueError), transaction(self.folder) as tx:
            tx.complete(self.flow, item["ticket"], "late")

    def test_transaction_covers_followups_and_duplicate_submissions(self):
        create(self.folder, dict(workers=2, limit=4))
        with transaction(self.folder) as tx:
            tx.claim(self.flow, "host-1")
            fast = tx.claim(self.flow, "host-2")
            self.assertIsNone(tx.claim(self.flow, "host-3"))
        with self.assertRaises(ValueError), transaction(self.folder) as tx:
            tx.complete(self.flow, fast["ticket"], "bad")
        with transaction(self.folder) as tx:
            self.assertEqual(len(tx.jobs("running")), 2)
            self.assertEqual(tx.jobs("ready"), [])
            self.assertTrue(tx.complete(self.flow, fast["ticket"], "ok"))
            self.assertFalse(tx.complete(self.flow, fast["ticket"], "ok"))
            self.assertEqual(len(tx.jobs("ready")), 1)
        with self.assertRaises(ValueError), transaction(self.folder) as tx:
            tx.complete(self.flow, fast["ticket"], "wrong")

    def test_pause_and_budget_samples_are_causal(self):
        create(self.folder, dict(workers=2, limit=3, points=[1, 3]))
        with transaction(self.folder) as tx:
            item = tx.claim(self.flow, "A")
            self.assertIsNone(tx.claim(self.flow, "B"))
            tx.pause()
            tx.complete(self.flow, item["ticket"], "ok")
            self.assertIsNone(tx.claim(self.flow, "B"))
            tx.pause(False)
        asyncio.run(drive(self.folder, self.flow, Delayed()))
        with transaction(self.folder, write=False) as tx:
            samples = tx.snapshot()["samples"]
            self.assertEqual([p["order"] for p in samples], [["slow"], ["slow", "fast", "review"]])
            self.assertTrue(all(p["usage"]["active"] == 0 for p in samples))
            self.assertNotIn("ticket", tx.snapshot()["calls"][0])
