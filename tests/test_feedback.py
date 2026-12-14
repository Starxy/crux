import tempfile
import unittest
from pathlib import Path

from crux.adapters.base import Response
from crux.adapters.fake import FakeAdapter
from crux.files import encode, parse_json, read_json
from crux.models import ScientistInput
from crux.storage import verify
from crux.workflow.replay import replay_run
from crux.workflow.runner import resume, start
from crux.workflow.steering import steer
from tests.support import EXAMPLE, ROOT, small, spec


class FeedbackTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    async def test_search_expands_and_evolves_from_debates(self):
        setup = spec(**read_json(ROOT/"templates/workflow-config.json"))
        path, partial = await start(self.root, setup, FakeAdapter(), pause_after=17)
        self.assertEqual(partial["status"], "paused")
        _, result = await resume(path, FakeAdapter())
        self.assertEqual(result["status"], "succeeded")
        self.assertLessEqual(result["calls"], 48)
        self.assertEqual(verify(path), result)
        self.assertEqual(len(result["meta_reviews"]), 2)
        self.assertEqual([d["hypothesis_id"] for d in result["overview"]["directions"]],
                         [r["id"] for r in result["ranking"]["standings"][:10]])
        self.assertTrue(result["meta_reviews"][0]["recurring"])
        self.assertEqual(len(result["selections"]), 6)
        self.assertEqual(len(result["hypotheses"][6]["parent_ids"]), 2)
        self.assertEqual(len(result["feedback_responses"]), 6)
        self.assertEqual(result["memory"][-1]["awaiting_review"], 0)
        self.assertEqual(result["memory"][-1]["sources"]["evolution"]["total"], 4)
        self.assertEqual(result["memory"][-1]["sources"]["generation"]["total"], 10)
        for row in result["feedback_responses"]:
            task = path/"tasks"/row["task_id"]/"1"
            req = read_json(task/"request.json")
            self.assertEqual(req["kind"], "evolve" if row["parent_ids"] else "generate")
            if req["kind"] == "generate":
                self.assertTrue(req["data"]["explored"])
                self.assertEqual(req["data"]["opportunities"],
                                 result["meta_reviews"][row["round"]-1]["opportunities"])
            self.assertEqual(row["parent_ids"], req["data"].get("parent_ids", []))
            self.assertEqual(row["responses"][0]["advice_id"], f"F{row['round']-1}-1")
            self.assertIn(f"meta-{row['round']-1}", read_json(task/"task.json")["dependencies"])
        self.assertIn("recheck", read_json(path/"tasks/r1-deep/1/request.json")["data"])
        focus = [read_json(path/f"tasks/generate-{i}/1/request.json")["data"]["focus"] for i in (1, 2)]
        self.assertEqual(focus, result["research_plan"]["focus_areas"][:2])
        self.assertEqual(read_json(path/"reviews/r1-full-H007.json")["rechecks"][0]["advice_id"], "F0-1")
        second = read_json(path/"tasks/meta-1/1/request.json")["data"]
        self.assertEqual(len(second["responses"]), 3)
        self.assertIn("debate-0", second["records"])
        self.assertEqual(len(second["records"]["debate-0"]["turns"]), 4)
        self.assertEqual((await replay_run(path))["new_calls"], 0)

    async def test_forged_feedback_or_adoption_fails_closed(self):
        class Bad(FakeAdapter):
            async def invoke(self, request, *, workdir):
                result = await super().invoke(request, workdir=workdir)
                body = parse_json(result.body.decode())
                if request.kind == mode:
                    if mode == "meta":
                        body["advice"][0]["sources"] = ["fabricated"]
                    else:
                        body["responses"] = []
                return Response(encode(body))

        for mode in ["meta", "evolve"]:
            path, failed = await start(self.root, spec(limits={"max_retries": 0}), Bad())
            self.assertEqual(failed["status"], "failed")
            self.assertEqual(len(failed["hypotheses"]), 4)
            self.assertIn("invalid output", failed["reason"])
            self.assertEqual(verify(path), failed)

    async def test_supervisor_redirects_last_slot_after_unsuccessful_revision(self):
        class WeakRevision(FakeAdapter):
            async def invoke(self, request, *, workdir):
                response = await super().invoke(request, workdir=workdir)
                if request.id == "r1-deep":
                    data = parse_json(response.body.decode())
                    data["reviews"][0].update(verdict="revise", weaknesses=["missing a necessary control"])
                    return Response(encode(data))
                return response

        # Six initial calls, two six-call rounds and exactly one synthesis.
        setup = spec(generation={"workers": 1}, evolution={"max_rounds": 2},
                     ranking={"max_matches": 0}, limits={"max_agent_invocations": 19})
        path, paused = await start(self.root, setup, WeakRevision(), pause_after=12)
        self.assertEqual(paused["status"], "paused")
        first, second = paused["memory"]
        self.assertEqual(first["next_tasks"][0]["strategy"], "grounding")
        self.assertEqual(second["remaining_calls"], 7)
        self.assertEqual(second["sources"]["evolution"], {"total": 1, "eligible": 0})
        self.assertEqual([r["task_id"] for r in second["next_tasks"]], ["expand-2"])
        _, final = await resume(path, WeakRevision())
        self.assertEqual((final["status"], final["calls"]), ("succeeded", 19))
        self.assertFalse(final["hypotheses"][-1]["parent_ids"])
        self.assertEqual(final["origins"]["H005"], "expand-2")
        self.assertEqual(final["memory"][1], second)
        self.assertEqual((await replay_run(path))["new_calls"], 0)

    async def test_scientist_seed_reviews_and_steer_do_not_transfer_scores(self):
        setup = small()
        setup.scientist = ScientistInput.model_validate(read_json(EXAMPLE/"scientist.json"))
        path, before = await start(self.root, setup, FakeAdapter())
        self.assertEqual(before["origins"]["H001"], "scientist")
        self.assertEqual(before["initial_ids"], ["H002"])
        self.assertEqual(len(before["reviews"]), 6)
        self.assertEqual(len(before["ranking"]["standings"]), 2)
        root, fork = steer(path, EXAMPLE/"feedback.json", "fake")
        child, after = await start(root, fork, FakeAdapter())
        self.assertEqual(verify(path), before)
        self.assertNotEqual(path, child)
        self.assertEqual(after["continued_from"], path.name)
        self.assertNotIn("parent", after)
        self.assertEqual(after["origins"]["H001"], "steering")
        self.assertEqual(fork.inputs.question.statement, read_json(EXAMPLE/"feedback.json")["refined_goal"])
        self.assertEqual(fork.steering.prior_goal, setup.inputs.question.statement)
        for task in ("plan", "generate-1"):
            data = read_json(child/f"tasks/{task}/1/request.json")["data"]
            self.assertEqual(data["question"]["statement"], fork.inputs.question.statement)
            self.assertEqual(data["prior_overview"]["synthesis"], before["overview"]["synthesis"])
            self.assertNotIn("directions", data["prior_overview"])
            self.assertNotIn("standings", data)
        self.assertEqual(after["hypotheses"][0]["statement"], before["hypotheses"][0]["statement"])
        review = read_json(child/"tasks/r0-full/1/request.json")["data"]
        self.assertIn("H001", review["expert_comments"])
        self.assertNotIn("standings", review)
        self.assertEqual(review["research_plan"]["required_constraints"], setup.scientist.constraints)
        self.assertEqual((await replay_run(child))["new_calls"], 0)
        feedback = self.root / "other.json"
        for body in ({}, {"reviews":[{"target_id":"H999","comment":"none"}]}, {"backend":"codex"}):
            feedback.write_bytes(encode(body))
            with self.assertRaises(ValueError):
                steer(path, feedback, "fake")
        with self.assertRaisesRegex(ValueError, "backend"):
            steer(path, EXAMPLE/"feedback.json", "codex")

    async def test_refine_while_paused_and_explicitly_change_novelty_preference(self):
        setup = small()
        setup.scientist = ScientistInput(require_novelty=True)
        path, paused = await start(self.root, setup, FakeAdapter(), pause_after=2)
        feedback = self.root/"goal.json"
        feedback.write_bytes(encode({"refined_goal": "Different question"}))
        _, fork = steer(path, feedback, "fake")
        self.assertTrue(fork.scientist.require_novelty)
        self.assertIsNone(fork.steering.prior_overview)
        self.assertEqual(verify(path), paused)
        child, _ = await start(self.root, fork, FakeAdapter(), pause_after=1)
        await resume(path, FakeAdapter())
        _, result = await resume(child, FakeAdapter())
        self.assertEqual(result["status"], "succeeded")
        self.assertFalse(result["ranking"]["standings"])
        self.assertEqual((await replay_run(child))["new_calls"], 0)
        feedback.write_bytes(encode({"require_novelty": False}))
        _, fork = steer(path, feedback, "fake")
        self.assertFalse(fork.scientist.require_novelty)

    async def test_adoption_does_not_substitute_for_independent_recheck(self):
        class Revision(FakeAdapter):
            async def invoke(self, request, *, workdir):
                response = await super().invoke(request, workdir=workdir)
                body = parse_json(response.body.decode())
                if request.kind == "evolve":
                    body["responses"][0]["decision"] = "adopt"
                if request.id == "r1-full":
                    check = body["reviews"][0]["rechecks"][0]
                    check.update(finding="unresolved", advice_id=ref)
                return Response(encode(body))

        for ref in ("F0-1", "F99-1"):
            path, result = await start(self.root, spec(limits={"max_retries": 0}), Revision())
            if ref == "F0-1":
                self.assertEqual(result["feedback_responses"][0]["responses"][0]["decision"], "adopt")
                self.assertEqual(read_json(path/"reviews/r1-full-H005.json")["rechecks"][0]["finding"],
                                 "unresolved")
                self.assertEqual((await replay_run(path))["new_calls"], 0)
            else:
                self.assertEqual(result["status"], "failed")
                self.assertIn("recheck each feedback ID", result["reason"])
