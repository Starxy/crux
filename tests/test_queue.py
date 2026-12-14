import tempfile
import unittest
from pathlib import Path

from crux.providers import Call, Reply, schema
from crux.store import Store, Budget, Busy

SPEC = {"goal": "Which mechanism predicts a change?", "limits": {
    "max_calls": 2, "max_tokens": 5000, "max_seconds": 240}}
CALL = Call("observation", "test", schema(summary=str), 200)


class DurableQueue(unittest.TestCase):
    def setUp(self):
        parent = tempfile.TemporaryDirectory()
        self.addCleanup(parent.cleanup)
        self.root = Path(parent.name) / "trial"
        Store.create(self.root, SPEC)

    def test_followups_and_outcome_are_atomic_and_idempotent(self):
        with Store(self.root) as db:
            with db.transaction():
                db.enqueue("first", "generation", "literature", {"round": 1})
                self.assertFalse(db.enqueue("first", "generation", "literature", {"round": 1}))
            job, = db.pending()
            ticket = db.claim(job, CALL)
            self.assertIsNone(db.claim(job, CALL))
            with self.assertRaises(RuntimeError), db.transaction():
                self.assertTrue(db.finish(ticket, "done", Reply({"summary": "OK"})))
                db.enqueue("child", "reflection", "screen", {})
                raise RuntimeError("simulated interruption")
            self.assertEqual(db.pending(), [])
            with db.transaction():
                self.assertTrue(db.finish(ticket, "done", Reply({"summary": "OK"})))
                db.enqueue("child", "reflection", "screen", {})
                self.assertFalse(db.finish(ticket, "done", Reply({"summary": "second"})))
        with Store(self.root) as db:
            self.assertEqual([j.key for j in db.pending()], ["child"])
            self.assertEqual(db.state["used"]["calls"], 1)
            self.assertEqual(db.receipts()[0]["response"]["answer"], {"summary": "OK"})
            db.verify()

    def test_restart_does_not_resend_unknown_or_refund_its_reservation(self):
        with Store(self.root) as db:
            with db.transaction():
                db.enqueue("first", "generation", "literature", {})
            db.claim(db.pending()[0], CALL)
            with self.assertRaises(Busy), Store(self.root):
                pass
        with Store(self.root) as db:
            self.assertFalse(db.pending())
            self.assertEqual(db.unresolved(), ["first"])
            self.assertEqual(db.state["used"]["tokens"], CALL.reservation())
            db.resolve("first", "retry", "operator confirmed remote stopped")
            ticket = db.claim(db.pending()[0], CALL)
            with db.transaction():
                db.finish(ticket, "done", Reply({"summary": "OK"}, usage={"total_tokens": 12}))
                db.enqueue("next", "reflection", "screen", {})
            self.assertEqual(db.state["used"]["tokens"], CALL.reservation()+12)
            with self.assertRaises(Budget):
                db.claim(db.pending()[0], CALL)
            self.assertEqual([r["status"] for r in db.receipts()], ["unknown", "done"])
            db.verify()

    def test_concurrent_claims_cannot_overspend_token_budget(self):
        with Store(self.root) as db:
            with db.transaction():
                for i in ("1", "2"):
                    db.enqueue(i, "generation", "literature", {})
            a, b = db.pending()
            expensive = Call("literature", "goal", schema(out=str), 2900)
            db.claim(a, expensive)
            with self.assertRaises(Budget):
                db.claim(b, expensive)
            self.assertEqual(db.state["used"]["calls"], 1)
            self.assertEqual(db.pending(), [b])


class Sampling(unittest.TestCase):
    def test_role_weight_is_shared_by_queued_tasks_and_discounted_by_busy_workers(self):
        from crux.store import Job
        from crux.supervisor import sample
        a, b, c = [Job(str(i),role,role,{},i) for i,role in
                   enumerate(["generation","generation","reflection"])]
        jobs = [a,b,c]
        weights = {"generation":4, "reflection":2}
        # A role gets one draw regardless of how many of its tasks are queued.
        self.assertEqual(sample(jobs,weights,[],.60)[0][0], a)
        self.assertEqual(sample(jobs,weights,[],.70)[0][0], c)
        self.assertEqual(sample(jobs,weights,[b],.60)[0][0], c)
        selected, adjusted = sample(jobs,weights,[b],.3)
        self.assertEqual(selected[:2],[a,b])
        self.assertEqual(adjusted,{"generation":2,"reflection":2})


class JournalBoundaries(unittest.TestCase):
    def test_changed_timing_and_sensitive_free_text_cannot_enter_the_ledger(self):
        with tempfile.TemporaryDirectory() as path:
            root = Path(path)/"trial"
            Store.create(root,SPEC)
            with Store(root) as db:
                with db.transaction():
                    db.enqueue("first","reflection","observation",{})
                ticket = db.claim(db.pending()[0],CALL)
                with db.transaction():
                    db.finish(ticket,"unknown",error="interrupt")
                with self.assertRaises(ValueError):
                    db.resolve("first","retry","Bearer "+"w"*24)
                self.assertEqual(db.unresolved(), ["first"])
                db.con.execute("UPDATE attempts SET start=start+1")
                with self.assertRaisesRegex(ValueError,"attempt"):
                    db.verify()
