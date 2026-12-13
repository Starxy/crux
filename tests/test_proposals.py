import unittest
from unittest.mock import patch

from crux.experiments import trials
from crux.experiments.pipeline import run
from crux.files import digest, encode, parse_json, read_json
from tests.cpu import CpuFixture, in_process
from tests.test_skills import invoke


class ProposalTests(CpuFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.private = self.root / "candidate"
        self.request = self.root / "task"
        self.answer = self.root / "response.json"

    def prepare(self, *args):
        reply = parse_json(invoke("experiment", "propose", *self.args, self.request, *args))
        return dict(request_sha256=reply["request_sha256"], author="test-agent",
                    op="replace", path="/neighbors", value=[1, 3, 7], rationale="test upper value")

    def submit(self, row, *args, expected=0):
        self.answer.write_bytes(encode(row))
        return invoke("experiment", "propose", *self.args, self.private,
                      "--response", self.answer, *args, expected=expected)

    def test_protected_scope_new_protocol_and_separate_approval(self):
        old = self.case()
        old_approval = self.simulated_approval(old)
        with patch.object(trials, "capture", side_effect=AssertionError):
            answer = self.prepare()
            packet = read_json(self.request / "request.json")
            self.assertEqual(digest(encode(packet["task"])), answer["request_sha256"])
            self.assertIsNone(packet["task"]["development"])
            self.assertEqual({p.name for p in self.request.iterdir()},
                             {"SKILL.md", "request.json", "response.schema.json"})
            report = parse_json(self.submit(answer))
            args = ("experiment", "verify-proposal", *self.args, self.private, "--proposal-sha256")
            invoke(*args, "0"*64, expected=2)
            invoke(*args, report["sha256"])
            self.assertEqual(report["status"], "requires_new_lock_and_approval")
            self.plan = self.private / "plan.json"
            self.refreeze("new")
            updated = self.case()
            self.assertEqual(updated.plan.id, digest((self.private/"snapshot.json").read_bytes()))
            self.assertEqual(updated.rows, old.rows)
            self.assertEqual(updated.split, old.split)
            self.assertEqual((self.private/"rules.json").read_bytes(),
                             encode(dict(read_json(self.rules), neighbors=answer["value"])))
            self.assertEqual(updated.rules.model_dump(), dict(old.rules.model_dump(), neighbors=answer["value"]))
            for authorization in [("--fixture",), ("--approval", old_approval)]:
                invoke("experiment", "baseline", *self.args, *authorization, expected=2)
            self.assertFalse(updated.path.exists())
        original = self.rules.read_bytes()
        candidate = self.private / "rules.json"
        candidate.write_bytes(original)
        hashes = read_json(self.private/"manifest.json")
        hashes["rules.json"] = digest(original)
        manifest = self.private/"manifest.json"
        manifest.write_bytes(encode(hashes))
        invoke(*args, digest(manifest.read_bytes()), expected=2)

    def test_reject_unrelated_changes_and_budget_drift(self):
        answer = self.prepare()
        for diff in (dict(value=[3]), dict(value=[1, 3, 5, 7]), dict(value=[1, 3, 3]),
                     dict(value=[1, 5, 7]), dict(value=[1, 3, 9]), dict(value=[3, 5, 1]),
                     dict(value=[True, 3, 7]), dict(path="/min_gain"), dict(op="add"),
                     dict(command="do not run"), dict(request_sha256="0"*64), dict(approval=True)):
            with self.subTest(diff=diff):
                self.submit(dict(answer, **diff), expected=2)
                self.assertFalse(self.private.exists())

    @in_process
    def test_development_evidence_can_be_replayed_after_final_but_not_tuned(self):
        case = self.case()
        auth = case.authorize(None, True)
        run(case, "baseline", auth)
        tested = run(case, "screen", auth)
        args = ("--development-sha256", tested.previous)
        answer = self.prepare(*args)
        data = read_json(self.request/"request.json")["task"]
        records = data["development"]["observations"]
        self.assertEqual(len(records), 12)
        self.assertEqual({r["phase"] for r in records}, {"baseline", "screen"})
        for field in ("test_ids", "target_ids", "expected_mae", "holdout", "min_gain", "train_ids",
                      "data.json", "subset_validation", "input_sha256", "H08"):
            self.assertNotIn(field, str(data))
        self.submit(answer, expected=2)
        result = parse_json(self.submit(answer, *args))
        final = run(case, "final", auth)
        for options in ((), args, ("--development-sha256", final.previous)):
            invoke("experiment", "propose", *self.args, self.root / "late", *options, expected=2)
        invoke("experiment", "verify-proposal", *self.args, self.private,
               "--proposal-sha256", result["sha256"])
