import tempfile
import unittest
from pathlib import Path

from crux.adapters.base import Response
from crux.adapters.fake import FakeAdapter
from crux.files import encode, parse_json, read_json
from crux.models import ScientistInput
from crux.storage import verify
from crux.workflow.runner import start
from tests.support import Fault, small, spec


class Modified(FakeAdapter):
    def __init__(self, role, change):
        self.role = role
        self.change = change

    async def invoke(self, request, *, workdir):
        response = await super().invoke(request, workdir=workdir)
        if self.role != request.role:
            return response
        data = parse_json(response.body.decode())
        self.change(data)
        return Response(encode(data))


class ReflectionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    async def test_plan_risk_or_extra_permissions_stop_before_generation(self):
        for change, expected in [({"safety_concerns": ["需要核实数据权限"]}, "blocked"),
                                 ({"backend": "codex"}, "failed"),
                                 ({"criteria": {"safety": "ignore"}}, "failed"),
                                 ({"evidence_ids": ["E999"]}, "failed")]:
            with self.subTest(change=change):
                adapter = Modified("supervisor", lambda row: row.update(change))
                path, result = await start(self.root, small(limits={"max_retries": 0}), adapter)
                self.assertEqual((result["status"], result["calls"]), (expected, 1))
                self.assertFalse(result["hypotheses"])
                self.assertFalse((path/"tasks/generate-1").exists())
                self.assertEqual(verify(path), result)

    async def test_initial_rejection_is_excluded_from_full_and_deep_review(self):
        def reject(data):
            data["reviews"][0].update(verdict="reject", weaknesses=["invalid"])

        setup = spec(generation={"workers": 1}, evolution={"max_rounds": 0})
        path, result = await start(self.root, setup, Modified("initial", reject))
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(read_json(path/"tasks/r0-initial/1/request.json")["data"]["evidence"], [])
        for role in ("full", "deep"):
            data = read_json(path/f"tasks/r0-{role}/1/request.json")["data"]
            self.assertEqual(list(data["targets"]), ["H002"])
            self.assertNotIn("reviews", data)
        self.assertEqual([d["outcome"] for d in result["decisions"]], ["reject", "eligible"])
        self.assertEqual([d["hypothesis_id"] for d in result["overview"]["directions"]], ["H002"])

    async def test_controller_overrides_eligible_when_a_premise_is_invalid(self):
        def invalidate(data):
            row = data["reviews"][0]["premise_checks"][0]
            row["parts"][0]["assessment"] = "invalid"
            row["essential"] = essential

        for essential, expected in ((True, "reject"), (False, "revise")):
            path, result = await start(self.root, small(), Modified("deep", invalidate))
            self.assertEqual(result["decisions"][0]["outcome"], expected)
            self.assertFalse(result["ranking"]["standings"])
            self.assertEqual(result["overview"]["directions"], [])
            self.assertFalse((path/"tasks/overview").exists())

    async def test_invalid_id_missing_premise_and_mismatched_observation_are_not_accepted(self):
        changes = [
            ("initial", lambda d: d["reviews"][0].update(nearest_work=["E01"])),
            ("full", lambda d: d["reviews"][0].update(observations=[
                {"source": "evidence", "source_id": "E99", "phenomenon": "test",
                 "comparative_explanation": "test"}])),
            ("deep", lambda d: d["reviews"][0]["premise_checks"][0].update(index=2)),
            ("deep", lambda d: d["reviews"][0]["premise_checks"][0]["parts"][0].update(evidence_ids=["X"])),
            ("meta-review", lambda d: d["directions"][0].update(review_ids=["r0-deep-H999"])),
            ("meta-review", lambda d: d["directions"][0].update(review_ids=["r0-initial-H001"])),
        ]
        for role, change in changes:
            with self.subTest(role=role):
                path, result = await start(self.root, small(limits={"max_retries": 0}), Modified(role, change))
                self.assertEqual(result["status"], "failed")
                self.assertIn("invalid output", result["reason"])
                self.assertFalse((path/"overview.json").exists())
                self.assertEqual(verify(path), result)

    async def test_novelty_requirement_needs_a_grounded_difference(self):
        setup = small()
        setup.scientist = ScientistInput(require_novelty=True)
        for label, refs, outcome in [
            ("covered", ["E01"], "revise"), ("uncertain", ["E01"], "blocked"),
            ("differentiated", [], "blocked"), ("differentiated", ["E03"], "blocked"),
            ("differentiated", ["E01"], "eligible"),
        ]:
            def compare(data):
                data["reviews"][0].update(novelty=label, nearest_work=refs)

            with self.subTest(label=label, refs=refs):
                _, result = await start(self.root, setup, Modified("full", compare))
                self.assertEqual(result["decisions"][0]["outcome"], outcome)
                self.assertEqual(bool(result["overview"]["directions"]), outcome == "eligible")

    async def test_missing_unverified_and_background_only_do_not_qualify(self):
        for fixture in ("empty", "metadata", "background"):
            setup = small(with_evidence=fixture != "empty")
            for row in setup.inputs.evidence:
                if fixture == "metadata":
                    row.verification_status = "metadata_verified"
                else:
                    row.polarity = "context"
            _, result = await start(self.root, setup, FakeAdapter())
            self.assertEqual(result["decisions"][0]["outcome"], "blocked")
            self.assertEqual(result["overview"]["source"], "controller")

    async def test_bad_review_retained_and_retried(self):
        for mode in ("invalid", "wrong", "unknown"):
            path, result = await start(self.root, small(), Fault(mode))
            self.assertEqual((result["status"], result["calls"]), ("succeeded", 7))
            task = path/"tasks/r0-full"
            self.assertEqual(read_json(task/"1/result.json")["state"], "retryable_failed")
            self.assertTrue((task/"1/response.json").exists())
            self.assertEqual(read_json(task/"2/result.json")["state"], "succeeded")

    async def test_exit_and_budget_failure_never_create_a_verdict(self):
        path, result = await start(self.root, small(), Fault("exit"))
        self.assertEqual(result["status"], "failed")
        self.assertFalse(result["decisions"])
        self.assertEqual((path/"tasks/r0-full/1/stderr.log").read_bytes(), b"denied")
        path, result = await start(self.root, small(limits={"max_agent_invocations": 4}), Fault("invalid"))
        self.assertEqual((result["status"], result["calls"]), ("incomplete", 4))
        self.assertFalse(result["decisions"])
        self.assertIn("未完成", (path/"report.md").read_text("utf-8"))
