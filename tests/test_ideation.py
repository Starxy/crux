import tempfile
import unittest
from pathlib import Path

from crux.adapters.base import Response
from crux.adapters.fake import FakeAdapter
from crux.config import Ranking
from crux.files import encode, parse_json, read_json
from crux.ranking import neighbors, replay, schedule, similarities, update
from crux.workflow.runner import retry, start
from tests.test_assessment import spec


class RankingTests(unittest.TestCase):
    def test_symmetry_tie_abstain_and_replay(self):
        self.assertEqual(update(1200, 1200, "a"), (1212, 1188))
        self.assertEqual(update(1200, 1200, "tie"), (1200, 1200))
        self.assertEqual(update(1300, 1000, "abstain"), (1300, 1000))
        a, b = update(1100, 1500, "b")
        self.assertAlmostEqual(a + b, 2600)
        self.assertEqual((b, a), update(1500, 1100, "a"))
        match = dict(id="M1", round=0, candidate_a="H1", candidate_b="H2", winner="a",
                     uncertainty=[], rationale="reason", evidence_ids=[])
        ids = ["H1", "H2"]
        skipped = dict(match, id="M2", winner="abstain")
        rows = replay(ids, [match, match, skipped], Ranking())
        self.assertEqual(rows["pairs_judged"], 1)
        self.assertEqual(rows["standings"][0], {"id": "H1", "elo": 1212, "played": 1, "abstained": 1})
        with self.assertRaisesRegex(ValueError, "conflicting"):
            replay(ids, [match, dict(match, winner="b")], Ranking())
        with self.assertRaisesRegex(ValueError, "ineligible"):
            replay(["H1"], [match], Ranking())

    def test_position_swap_and_reproducibility(self):
        ids = ["H1", "H2"]
        result = schedule(ids, set(ids), 2, Ranking(), 0)
        self.assertEqual(result, schedule(ids, set(ids), 2, Ranking(), 0))
        self.assertEqual(result[0], result[1][::-1])

    def test_similar_mechanism_is_only_a_hint(self):
        original = dict(id="H1", statement="One Idea", mechanism="same")
        self.assertEqual(similarities([original], dict(original, statement="one  IDEA")), ("H1", []))
        self.assertEqual(similarities([original], dict(original, statement="different")), (None, ["H1"]))

    def test_mutual_neighbors_do_not_merge(self):
        data = [
            dict(id="H1", statement="分组误差增加", mechanism="分组测量误差变化"),
            dict(id="H2", statement="训练步数不同", mechanism="不同随机种子影响比较"),
            dict(id="H3", statement="测量误差可能升高", mechanism="存在分组测量误差"),
        ]
        self.assertEqual(neighbors(data), [["H1", "H3"]])
        self.assertEqual(len(data), 3)


class DuplicateFake(FakeAdapter):
    async def invoke(self, request, *, workdir):
        output = await super().invoke(request, workdir=workdir)
        if request.kind == "generate":
            data = parse_json(output.body.decode())
            data["proposals"][1] = data["proposals"][0]
            return Response(encode(data))
        return output


class IdeationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    async def test_generation_competition_and_revision(self):
        setup = spec("ideate", generation={"workers": 1, "ideas_per_worker": 2})
        path, result = await start(self.root, setup, FakeAdapter())
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(len(result["hypotheses"]), 3)
        self.assertEqual(len(result["reviews"]), 6)
        self.assertEqual(len(result["matches"]), 4)
        self.assertTrue(result["ranking"]["disagreements"])
        self.assertEqual(result["ranking"], replay(
            ["H001", "H002", "H003"], result["matches"], setup.config.ranking,
        ))
        child = result["hypotheses"][-1]
        parent = child["parent_ids"][0]
        self.assertEqual(read_json(path / f"hypotheses/{parent}.json")["parent_ids"], [])
        inputs = read_json(path / f"tasks/evolve-1-{parent}/1/request.json")["data"]
        self.assertEqual(len(inputs["feedback"]), 2)
        judge = read_json(path / "tasks/M001/1/request.json")["data"]
        self.assertEqual(set(judge["targets"]), {"A", "B"})
        self.assertNotIn("reviews", judge)
        self.assertNotIn("id", judge["targets"]["A"])
        self.assertNotIn("parent_ids", judge["targets"]["B"])

    async def test_duplicate_retained_but_not_reviewed_twice(self):
        setup = spec("ideate", generation={"workers": 1}, evolution={"max_rounds": 0})
        path, result = await start(self.root, setup, DuplicateFake())
        self.assertEqual(result["duplicates"], {"H002": "H001"})
        self.assertTrue((path / "hypotheses/H002.json").is_file())
        self.assertEqual(len(result["reviews"]), 2)
        self.assertEqual(result["matches"], [])

    async def test_wrong_pair_binding_is_not_an_abstention(self):
        class Swapped(FakeAdapter):
            async def invoke(self, request, *, workdir):
                response = await super().invoke(request, workdir=workdir)
                if request.kind == "pairwise":
                    output = parse_json(response.body.decode())
                    output["judgment"].update(candidate_a="B", candidate_b="A")
                    return Response(encode(output))
                return response

        setup = spec("ideate", generation={"workers": 1}, limits={"max_retries": 0})
        _, result = await start(self.root, setup, Swapped())
        self.assertEqual(result["status"], "failed")
        self.assertIn("pair labels", result["reason"])
        self.assertEqual(result["matches"], [])

    async def test_skipping_failed_match_never_fakes_a_vote_or_skips_reviews(self):
        class MissingReverse(FakeAdapter):
            async def invoke(self, request, *, workdir):
                if request.id == "M002":
                    return Response(exit_code=1)
                return await super().invoke(request, workdir=workdir)

        setup = spec("ideate", generation={"workers": 1})
        path, original = await start(self.root, setup, MissingReverse())
        self.assertEqual(original["status"], "failed")
        child, result = await retry(path, FakeAdapter(), skip_failed_matches=True)
        self.assertEqual([m["id"] for m in result["skipped_matches"]], ["M002"])
        self.assertEqual([m["id"] for m in result["matches"]], ["M001", "M003", "M004"])
        self.assertIn("排名不完整", (child / "report.md").read_text("utf-8"))
        self.assertEqual(len(result["reviews"]), 6)
        self.assertEqual(sum(row["played"] for row in result["ranking"]["standings"]), 6)

    async def test_no_ranking_when_blocked(self):
        _, result = await start(self.root, spec("ideate", with_evidence=False), FakeAdapter())
        self.assertEqual(result["ranking"]["standings"], [])
        self.assertEqual(result["matches"], [])
        self.assertEqual(len(result["hypotheses"]), 4)
        self.assertIn("stop", result)

    async def test_zero_matches_is_exploration_not_a_win(self):
        setup = spec("ideate", generation={"workers": 1}, ranking={"max_matches": 0})
        _, result = await start(self.root, setup, FakeAdapter())
        self.assertEqual(result["matches"], [])
        self.assertEqual(result["selections"][0]["parent_id"], "H001")
        self.assertIn("没有有效裁决", result["selections"][0]["reason"])
        self.assertEqual(result["hypotheses"][-1]["parent_ids"], ["H001"])

    async def test_partial_run_preserves_old_hypotheses(self):
        setup = spec("ideate", limits={"max_agent_invocations": 4})
        path, result = await start(self.root, setup, FakeAdapter())
        self.assertEqual(result["status"], "incomplete")
        self.assertEqual(result["calls"], 4)
        self.assertEqual(len(list((path / "hypotheses").glob("*.json"))), 4)
        self.assertEqual(len(result["decisions"]), 4)
        self.assertEqual(result["matches"], [])

    async def test_equal_input_single_agent_baseline(self):
        setup = spec("baseline")
        path, result = await start(self.root, setup, FakeAdapter())
        self.assertEqual(result["calls"], 1)
        self.assertEqual(len(result["hypotheses"]), 4)
        self.assertEqual(result["reviews"], [])
        self.assertEqual(read_json(path / "tasks/solo/1/request.json")["data"]["evidence"],
                         setup.inputs.model_dump()["evidence"])
