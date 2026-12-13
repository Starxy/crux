import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from crux.adapters.base import Response
from crux.adapters.fake import FakeAdapter
from crux.blind import export_blind, score_blind
from crux.comparison import contrast
from crux.config import Ranking
from crux.files import encode, parse_json, read_json
from crux.methods import versions
from crux.storage import verify
from crux.workflow.replay import replay_run
from crux.workflow.runner import resume, start
from crux.workflow.tournament import dispute, priority_pairs
from tests.test_assessment import Fault, spec
from tests.test_contracts import EXAMPLE


def setup():
    s = spec("ideate", **read_json(EXAMPLE / "debate.json"))
    s.skills = versions()
    return s


class DebateTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    async def test_disagreement_resume_replay_and_blinding(self):
        path, paused = await start(self.root, setup(), FakeAdapter(), pause_after=10)
        self.assertEqual(paused["status"], "paused")
        with self.assertRaisesRegex(ValueError, "completed"):
            await replay_run(path)
        _, final = await resume(path, FakeAdapter())
        self.assertEqual((final["status"], final["calls"]), ("succeeded", 24))
        self.assertEqual(len(final["debates"]), 2)
        self.assertEqual(len(final["matches"]), 6)
        self.assertEqual(final["stop"], "已达计划轮次")
        self.assertEqual(final["schedules"][0]["remaining_calls"], 12)
        self.assertEqual(sum(row["played"] for row in final["ranking"]["standings"]), 12)
        turn = read_json(path / "tasks/reply-0-2/1/request.json")["data"]
        self.assertEqual(len(turn["turns"]), 3)
        self.assertNotIn("id", turn["targets"]["A"])
        judge = read_json(path / "tasks/M003/1/request.json")["data"]
        self.assertEqual(len(judge["turns"]), 4)
        self.assertNotIn("winner", str(judge))
        self.assertNotIn("ranking", judge)
        self.assertEqual(verify(path), final)
        events = (path / "events.jsonl").read_bytes()
        with patch.object(FakeAdapter, "invoke", side_effect=AssertionError):
            self.assertEqual((await replay_run(path))["new_calls"], 0)
        self.assertEqual((path / "events.jsonl").read_bytes(), events)
        with patch("crux.workflow.tournament.priority_pairs", return_value=[]):
            with self.assertRaisesRegex(ValueError, "replay"):
                await replay_run(path)
        (path/"debates/r1.json").write_bytes(b"{}")
        with self.assertRaisesRegex(ValueError, "changed artifact"):
            await replay_run(path)

    async def test_no_spare_budget_for_comparisons_or_follow_up(self):
        for cap, children in [(6, 0), (10, 1)]:
            s = setup()
            s.config.limits.max_agent_invocations = cap
            path, result = await start(self.root, s, FakeAdapter())
            self.assertEqual(result["status"], "succeeded")
            self.assertEqual(result["debates"], [])
            self.assertEqual(result["matches"], [])
            self.assertLessEqual(result["calls"], cap)
            self.assertEqual(len(result["hypotheses"]), 4 + children)
            self.assertEqual((await replay_run(path))["recorded_calls"], result["calls"])
            if not children:
                self.assertIn("不足", result["stop"])

    async def test_abstentions_trigger_but_never_award_points(self):
        class Abstain(FakeAdapter):
            async def invoke(self, request, *, workdir):
                result = await super().invoke(request, workdir=workdir)
                if request.kind == "pairwise":
                    row = parse_json(result.body.decode())
                    row["judgment"]["winner"] = "abstain"
                    return Response(encode(row))
                return result

        path, result = await start(self.root, setup(), Abstain())
        self.assertEqual(result["debates"][0]["trigger"], "abstention")
        self.assertEqual(result["ranking"]["pairs_judged"], 0)
        self.assertEqual(sum(s["abstained"] for s in result["ranking"]["standings"]), 12)
        self.assertEqual((await replay_run(path))["debates"], 2)

    async def test_invalid_link_or_argument_never_reaches_final_judge(self):
        class Bad(FakeAdapter):
            async def invoke(self, request, *, workdir):
                result = await super().invoke(request, workdir=workdir)
                if request.kind != kind:
                    return result
                data = parse_json(result.body.decode())
                if kind == "proximity":
                    data["links"][0]["neighbor"] = data["links"][0]["source"]
                else:
                    data["arguments"][0]["evidence_ids"] = ["E999"]
                return Response(encode(data))

        for kind in ("proximity", "reply"):
            s = setup()
            s.config.limits.max_retries = 0
            path, result = await start(self.root, s, Bad())
            self.assertEqual(result["status"], "failed")
            self.assertIn("invalid output", result["reason"])
            self.assertFalse((path/"tasks/M003").exists())

    async def test_different_predictions_survive_and_hints_share_labels(self):
        class Related(FakeAdapter):
            async def invoke(self, request, *, workdir):
                reply = await super().invoke(request, workdir=workdir)
                output = parse_json(reply.body.decode())
                if request.kind == "generate":
                    a, b = output["proposals"]
                    b.update(statement=a["statement"], mechanism=a["mechanism"],
                             testable_predictions=["opposite prediction"])
                if request.kind == "proximity":
                    output["links"][0]["relation"] = "overlap"
                return Response(encode(output))

        path, final = await start(self.root, spec("ideate", ranking={"proximity": "mechanism"},
                                                   evolution={"max_rounds": 0}), Related())
        self.assertFalse(final["duplicates"])
        self.assertEqual(len(final["reviews"]), 8)
        directory = self.root / "blind"
        sha = export_blind([path], directory)
        view = score_blind([path], directory, expected=sha)
        paired = view["graph_comparison"][path.name]
        self.assertEqual(paired["mechanism"]["hints"], 1)
        self.assertEqual(paired["lexical"]["missing"], 6)
        self.assertEqual(paired["mechanism"]["pairs"], paired["lexical"]["pairs"])
        self.assertIsNone(paired["mechanism"]["false_negative_rate"])
        self.assertNotIn("overlap", (directory / "review/materials.md").read_text("utf-8"))

    async def test_independent_factor_and_non_debate_replay(self):
        s = setup()
        s.config.ranking.debate_rounds = 0
        control, original = await start(self.root, s, FakeAdapter())
        treatment, _ = await start(self.root, setup(), FakeAdapter())
        result = contrast(control, treatment, "debate_rounds")
        self.assertEqual(result["treatment"]["calls"] - original["calls"], 8)
        self.assertEqual((await replay_run(control))["debates"], 0)
        old, _ = await start(self.root, spec(), Fault("invalid"))
        self.assertEqual((await replay_run(old))["recorded_calls"], 4)

    def test_concordant_votes_and_nearby_priority(self):
        m = {"candidate_a": "H1", "candidate_b": "H2", "winner": "a"}
        reverse = {"candidate_a": "H2", "candidate_b": "H1", "winner": "b"}
        self.assertEqual(dispute([m, reverse]), (None, "no_dispute"))
        state = {"graphs": [{"links": [dict(source="H3", neighbor="H2", relation="overlap")]}],
                 "matches": [], "ranking": {"standings": [dict(id="H1"), dict(id="H2")]}}
        pairs = priority_pairs(["H1", "H2", "H3"], {"H3"}, state, Ranking(proximity="mechanism"), 1)
        self.assertEqual(set(pairs[0]), {"H3", "H2"})
