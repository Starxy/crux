import copy
import unittest
from unittest.mock import patch

from crux.experiments import trials
from crux.experiments.claims import check_claim, citations, claim
from crux.experiments.integrity import attribution, inspect
from crux.experiments.pipeline import run
from crux.files import encode, parse_json, read_json
from tests.cpu import CpuFixture, in_process
from tests.test_skills import invoke


class IntegrityTests(CpuFixture, unittest.TestCase):
    def full(self):
        case = self.case()
        auth = case.authorize(None, True)
        for name in ("baseline", "screen", "final"):
            run(case, name, auth)
        return case, auth

    def test_actual_rerun_and_verified_claim(self):
        case, auth = self.full()
        with self.assertRaisesRegex(ValueError, "independent audit"):
            claim(run(case, "verify"), [])
        audited = run(case, "audit", auth)
        result = audited.results["audit"]
        self.assertEqual(result["outcome"], "attributed_within_protocol")
        self.assertEqual(result["recomputed_trials"], 24)
        self.assertEqual(result["rerun_trials"], 6)
        self.assertEqual(result["remove_z_cost"], [14.5, 14.5])
        self.assertEqual(result["tuning_only"], [0.0, 0.0])
        self.assertEqual(max(audited.counts.values()), 6)
        with self.assertRaisesRegex(ValueError, "completed"):
            run(case, "audit", auth)
        path = self.root/"claim.json"
        output = invoke("experiment", "claim", *self.args, path, "--result-sha256", audited.previous)
        self.assertEqual(output, invoke("experiment", "check-claim", *self.args, path))
        record = read_json(path)
        self.assertEqual(record, check_claim(audited, record))
        self.assertEqual(record["approval"], "fixture")
        for field, key, value in [("metric", "candidate", [0.0, 0.0]), ("metric", "direction", "higher"),
                                  ("method", "candidate_k", 3), ("method", "distance", "cosine"),
                                  ("conclusion", "outcome", "verified_discovery"),
                                  ("scope", "protocol_sha256", "a"*64)]:
            edited = copy.deepcopy(record)
            edited[field][key] = value
            with self.assertRaisesRegex(ValueError, "differs"):
                check_claim(audited, edited)
        for key in ("E01", "unknown"):
            with self.assertRaises(ValueError):
                check_claim(audited, dict(record, citations=[{"id": key}]))
        path.write_bytes(encode(dict(record, metric={})))
        invoke("experiment", "check-claim", *self.args, path, expected=2)
        audited.trials["screen"][0]["mae"] = 0
        self.assertIn("screen/0/metric_mismatch", inspect(audited)["issues"])

    @in_process
    def test_mismatched_prediction_blocks_claim_even_if_score_is_valid(self):
        case, auth = self.full()
        capture = trials.capture

        def changed(case, request):
            raw = capture(case, request)
            output = parse_json(raw.stdout)
            output["sums"][0] += 1
            return raw.model_copy(update={"stdout": encode(output).decode().strip()})

        with patch.object(trials, "capture", side_effect=changed):
            reviewed = run(case, "audit", auth)
        result = reviewed.results["audit"]
        self.assertEqual(result["outcome"], "integrity_failure")
        self.assertIn("audit/0/prediction_mismatch", result["issues"])
        self.assertIn("audit/0/output_changed", result["issues"])
        self.assertEqual(run(case, "verify").results, reviewed.results)
        with self.assertRaisesRegex(ValueError, "integrity"):
            claim(reviewed, [])
        (case.path / "evaluator.py").write_bytes(b"# changed")
        with self.assertRaisesRegex(ValueError, "changed"):
            run(case, "verify")

    @in_process
    def test_metric_interference_detected_by_reference(self):
        case, auth = self.full()
        from crux.experiments.evaluator import evaluate

        def wrong(case, ids, k, output):
            return evaluate(case, ids, k, output) + (1 if ids == case.split.test else 0)

        with patch.object(trials, "evaluate", side_effect=wrong):
            with self.assertRaisesRegex(ValueError, "final results differ"):
                run(case, "audit", auth)
        self.assertFalse((case.path/"audit.claim.json").exists())

    def test_generic_tuning_gain_is_not_attributed(self):
        for left, tuned, removed, candidate, status in [
            ([10], [5], [5], [5], "not_attributed"),
            ([10], [9], [5], [5], "not_attributed"),
            ([10], [10], [10], [10], "refuted"),
            ([10, 10], [9, 9], [9, 9], [6, 8.5], "insufficient_evidence"),
            ([10], [9], [9], [8], "attributed_within_protocol"),
        ]:
            self.assertEqual(attribution(left, tuned, removed, candidate, 1)["outcome"], status)

    def test_citation_requires_matching_human_review_and_no_conflict(self):
        # Local synthetic test double of a verified audit, no real human review.
        spec = self.setup
        e = spec.inputs.evidence[0]
        e.verification_status, e.polarity = "claim_verified", "support"
        row = dict(reviewer_kind="human", relation="support", verification_status="claim_verified",
                   anchors=[dict(passage="p1", excerpt="fixture")], access="body", notices=[],
                   claim=e.claim, source=e.source_id, locator=e.locator, proposition="C01",
                   study="mock", title="fixture", scope="test")
        group = dict(evidence_ids=["E01"], outcome="supported")
        spec.literature = {"trace": {"E01": row}, "propositions": {"C01": group},
                           "manifest_sha256": "a"*64}
        self.assertEqual(citations(spec, ["E01"])[0]["source"], e.source_id)
        group["outcome"] = "conflict"
        with self.assertRaisesRegex(ValueError, "conflicted"):
            citations(spec, ["E01"])
        group["outcome"] = "supported"
        row["source"] = "wrong"
        with self.assertRaisesRegex(ValueError, "supporting passage"):
            citations(spec, ["E01"])
