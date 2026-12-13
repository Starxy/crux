import shutil
import unittest
from unittest.mock import patch

from crux.experiments import trials
from crux.experiments.claims import claim
from crux.experiments.pipeline import PHASES, run
from crux.files import digest, encode, parse_json, read_json
from tests.cpu import CpuFixture, in_process_capture
from tests.test_skills import invoke


def complete(case, auth):
    for phase in PHASES:
        result = run(case, phase, auth)
        rejected = []
        for row, log in zip(result.trials[phase], result.captures[phase], strict=True):
            if row["status"] != "ok":
                rejected.append((row["space"], row["k"], row["seed"], row["status"],
                                 log.exit_code, log.milliseconds, log.stderr))
        if rejected:
            raise AssertionError(f"paper fixture failed at {phase}: {rejected}")
        required = {"baseline": "reproduced", "screen": "selected"}.get(phase)
        if required and result.results[phase]["outcome"] != required:
            raise AssertionError(f"paper fixture stopped at {phase}: {result.results[phase]}")
    return result


class PaperTests(CpuFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.enterContext(patch.object(trials, "capture", new=in_process_capture))
        case = self.case()
        self.session = complete(case, case.authorize(None, True))
        self.claim = self.root / "claim.json"
        self.claim.write_bytes(encode(claim(self.session, [])))
        self.draft, self.review, self.revised, self.meta = (
            self.root / name for name in ["v1", "review", "v2", "meta"]
        )
        self.replies = self.demo / "responses.json"
        self.judgment = self.demo / "meta.json"
        self.original = parse_json(invoke("paper", "draft", *self.args, self.claim, self.draft))
        self.reviewed = parse_json(invoke("paper", "review", *self.args, self.draft, self.review,
                                          "--paper-sha256", self.original["sha256"], "--simulate"))

    def respond(self, status=0):
        return invoke("paper", "respond", *self.args, self.review, self.revised,
                      "--input", self.replies, expected=status)

    def assess(self, status=0):
        return invoke("paper", "meta", *self.args, self.revised, self.meta,
                      "--input", self.judgment, expected=status)

    def test_replay_version_history_and_pending_experiment_without_calls(self):
        with patch.object(trials, "capture", side_effect=AssertionError):
            result = parse_json(self.respond())
            self.assertEqual(result["version"], 2)
            meta = parse_json(self.assess())
            self.assertEqual((meta["pending"], meta["status"]), (["R2"], "revalidate"))
            self.assertEqual((self.meta/"v001.md").read_bytes(), (self.draft/"manuscript.md").read_bytes())
            self.assertEqual((self.meta/"v002.md").read_bytes(), (self.revised/"manuscript.md").read_bytes())
            self.assertIn("合成样例", (self.meta/"manuscript.md").read_text("utf8"))
            self.assertIn("样本数乘以二", (self.meta/"manuscript.md").read_text("utf8"))
            self.assertIn("待解决", (self.meta/"02-respond.md").read_text("utf8"))
            check = ["paper", "verify", *self.args, self.meta]
            invoke(*check, "--paper-sha256", self.original["sha256"], expected=2)
            self.assertTrue(parse_json(invoke(*check, "--paper-sha256", meta["sha256"]))["verified"])
            invoke("paper", "review", *self.args, self.meta, self.root / "never", "--simulate", expected=2)
            (self.meta/"manuscript.md").write_bytes(b"fabricated claim")
            manifest = read_json(self.meta/"manifest.json")
            manifest["manuscript.md"] = digest(b"fabricated claim")
            (self.meta/"manifest.json").write_bytes(encode(manifest))
            invoke(*check, expected=2)

    def test_refuse_false_closure_missing_or_duplicate_replies_and_invented_data(self):
        base = read_json(self.replies)
        first, second = base["replies"]
        for items in [[first], [first, first], [dict(first, evidence_ids=["E01"]), second],
                      [first, dict(second, action="rebut")],
                      [first, dict(second, action="supplement", study_sha256="0"*64)]]:
            self.replies.write_bytes(encode(dict(base, replies=items)))
            self.respond(2)
            self.assertFalse(self.revised.exists())
        self.replies.write_bytes(encode(base))
        self.respond()
        decisions = read_json(self.judgment)
        self.judgment.write_bytes(encode(dict(decisions, actor=base["actor"])))
        self.assess(2)
        decisions["rulings"][1]["disposition"] = "addressed"
        self.judgment.write_bytes(encode(decisions))
        self.assess(2)
        self.assertFalse(self.meta.exists())
        bad = read_json(self.claim)
        bad["metric"]["candidate"][0] += 1
        self.claim.write_bytes(encode(bad))
        invoke("paper", "draft", *self.args, self.claim, self.root / "bad", expected=2)

    def test_supplement_needs_new_approved_audited_batch(self):
        self.respond()
        self.assess()
        response = read_json(self.replies)
        row = dict(response["replies"][1], action="supplement", reason="test-only study",
                   study_sha256=self.session.previous)
        self.replies.write_bytes(encode(dict(response, replies=[row])))
        study = self.root/"study"
        arguments = ["paper", "respond", *self.args, self.meta, study, "--input", self.replies]
        invoke(*arguments, "--study", self.origin, self.plan, self.lock, self.sha,
               self.session.previous, expected=2)
        # A second synthetic experiment is created solely to exercise the positive test path.
        newer = self.root / "other"
        shutil.copytree(self.demo, newer)
        rows = read_json(newer/"data.json")
        for sample in rows:
            if sample["id"].startswith("H"):
                sample["x"] += 100
                sample["y"] += 100
        (newer/"data.json").write_bytes(encode(rows))
        self.plan = newer/"plan.json"
        self.refreeze("other")
        case = self.case()
        session = complete(case, case.authorize(self.simulated_approval(case), False))
        row["study_sha256"] = session.previous
        self.replies.write_bytes(encode(dict(response, replies=[row])))
        opts = ["--study", self.origin, self.plan, self.lock, self.sha, session.previous]
        result = parse_json(invoke(*arguments, *opts))
        self.assertEqual(result["version"], 3)
        self.assertEqual(result["pending"], ["R2"])
        previous_args = arguments[2:7]
        invoke("paper", "verify", *previous_args, study, expected=2)
        invoke("paper", "verify", *previous_args, study, *opts)
        self.assertTrue((study / f"study-{session.previous}.json").is_file())
        meta = read_json(self.judgment)
        # A further request for new validation cannot be met by resubmitting this same batch.
        repeat = self.root / "revalidate"
        meta["rulings"] = [dict(meta["rulings"][1], disposition="revalidate", reason="new cohort needed")]
        self.judgment.write_bytes(encode(meta))
        invoke("paper", "meta", *previous_args, study, repeat, "--input", self.judgment, *opts)
        invoke("paper", "respond", *previous_args, repeat, self.root/"reuse",
               "--input", self.replies, *opts, expected=2)
        self.assertFalse((self.root/"reuse").exists())

        # A genuinely different third set of synthetic test rows remains admissible.
        third = self.root / "third"
        shutil.copytree(newer, third)
        for sample in rows:
            if sample["id"].startswith("H"):
                sample["x"] += 100
                sample["y"] += 100
        (third/"data.json").write_bytes(encode(rows))
        self.plan = third/"plan.json"
        self.refreeze("third")
        case = self.case()
        again = complete(case, case.authorize(self.simulated_approval(case), False))
        self.replies.write_bytes(encode(dict(response, replies=[dict(row, study_sha256=again.previous)])))
        third_opts = ["--study", self.origin, self.plan, self.lock, self.sha, again.previous]
        later = self.root / "later"
        newest = parse_json(invoke("paper", "respond", *previous_args, repeat, later,
                                   "--input", self.replies, *opts, *third_opts))
        self.assertEqual((newest["version"], newest["status"]), (4, "awaiting_meta_review"))
        invoke("paper", "verify", *previous_args, later, *opts, *third_opts)
        meta["rulings"] = [dict(meta["rulings"][0], disposition="addressed", reason="test-only adjudication")]
        self.judgment.write_bytes(encode(meta))
        closed = parse_json(invoke("paper", "meta", *previous_args, study, self.root / "closed",
                                   "--input", self.judgment, *opts))
        self.assertEqual(closed["status"], "review_complete")
        self.assertTrue(closed["simulated"])
