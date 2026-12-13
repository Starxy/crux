import tempfile
import unittest
from pathlib import Path

from crux.adapters.base import Response
from crux.adapters.fake import FakeAdapter
from crux.comparison import contrast
from crux.files import encode, parse_json, read_json
from crux.methods import versions
from crux.storage import verify
from crux.workflow.runner import resume, start
from tests.test_assessment import Fault, spec
from tests.test_contracts import EXAMPLE
from tests.test_skills import invoke


class FeedbackTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    async def test_combination_alternative_and_recheck_on_resume(self):
        setup = spec("ideate", **read_json(EXAMPLE / "feedback.json"))
        setup.skills = versions()
        path, paused = await start(self.root, setup, FakeAdapter(), pause_after=8)
        self.assertEqual(paused["status"], "paused")
        meta = (path/"feedback/meta-0.json").read_bytes()
        _, result = await resume(path, FakeAdapter())
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(result["calls"], 18)
        self.assertEqual(verify(path), result)
        self.assertEqual(meta, (path/"feedback/meta-0.json").read_bytes())
        self.assertEqual(len(result["meta_reviews"]), 2)
        self.assertTrue(result["meta_reviews"][0]["recurring"])
        self.assertEqual([s["strategy"] for s in result["selections"]], setup.config.evolution.strategies)
        self.assertEqual(len(result["hypotheses"][5]["parent_ids"]), 2)
        self.assertEqual(len(result["feedback_responses"]), 4)
        for i, response in enumerate(result["feedback_responses"]):
            task = path / "tasks" / response["task_id"] / "1"
            req = read_json(task / "request.json")
            self.assertEqual(req["kind"], "generate" if i == 2 else "evolve")
            self.assertCountEqual(response["parent_ids"], req["data"]["targets"])
            self.assertEqual(response["parent_ids"], result["selections"][i]["parent_ids"])
            if len(response["parent_ids"]) > 1:
                self.assertEqual(response["parent_ids"], req["data"]["parent_ids"])
            self.assertEqual(response["children"], [result["hypotheses"][4+i]["id"]])
            self.assertEqual(response["responses"][0]["advice_id"], f"F{i//2}-1")
            self.assertIn(f"meta-{i//2}", read_json(task/"task.json")["dependencies"])
        data = read_json(path/"tasks/r1-domain/1/request.json")["data"]
        self.assertEqual(set(data["recheck"][0]), {"id", "recheck"})
        self.assertNotIn("records", data)
        self.assertNotIn("advice", read_json(path/"tasks/M004/1/request.json")["data"])
        second = read_json(path/"tasks/meta-1/1/request.json")["data"]
        self.assertEqual(len(second["responses"]), 2)
        self.assertEqual(len(second["history"]), 1)

    async def test_single_factor_and_original_baseline(self):
        options = {"generation": {"workers": 1}, "evolution": {"feedback": True}}
        control, off = await start(self.root, spec("ideate", generation={"workers": 1}), FakeAdapter())
        treatment, on = await start(self.root, spec("ideate", **options), FakeAdapter())
        result = parse_json(invoke("compare", control, treatment, "--factor", "feedback"))
        self.assertEqual((result["from"], result["to"]), (False, True))
        self.assertEqual(result["treatment"]["calls"], result["control"]["calls"] + 1)
        self.assertEqual(on["calls"], off["calls"]+1)
        self.assertTrue(read_json(treatment/"tasks/meta-0/1/request.json")["data"]["disagreements"])
        with self.assertRaisesRegex(ValueError, "did not change"):
            contrast(control, treatment, "strategies")
        changed, _ = await start(self.root, spec("ideate", evolution={"feedback": True}), FakeAdapter())
        with self.assertRaisesRegex(ValueError, "identical"):
            contrast(control, changed, "feedback")
        _, solo = await start(self.root, spec("baseline", **options), FakeAdapter())
        self.assertEqual(solo["calls"], 1)
        self.assertNotIn("meta_reviews", solo)

    async def test_bounded_even_with_bad_sources_or_replies(self):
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

        setup = spec("ideate", evolution={"feedback": True}, limits={"max_retries": 0})
        for mode in ["meta", "evolve"]:
            path, failed = await start(self.root, setup, Bad())
            self.assertEqual(failed["status"], "failed")
            self.assertEqual(len(failed["hypotheses"]), 4)
            self.assertEqual(failed["calls"], 7 if mode == "meta" else 8)
            self.assertIn("invalid output", failed["reason"])
            self.assertEqual(verify(path), failed)

    async def test_retry_error_and_no_combination_partner(self):
        setup = spec("ideate", evolution={"feedback": True, "strategies": ["combine"]},
                     generation={"workers": 1, "ideas_per_worker": 1})
        path, result = await start(self.root, setup, Fault("invalid"))
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(result["selections"][0]["strategy"], "simplify")
        data = read_json(path/"tasks/meta-0/1/request.json")["data"]
        self.assertEqual(data["records"]["error-r0-domain-1"]["cause"], "execution_or_format")
        self.assertEqual(len(result["hypotheses"][1]["parent_ids"]), 1)
