import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from crux.adapters.base import Response
from crux.adapters.fake import FakeAdapter
from crux.files import encode, parse_json, read_json
from crux.ranking import clusters
from crux.storage import verify
from crux.workflow.proximity import pair_signals, similarities
from crux.workflow.replay import replay_run
from crux.workflow.runner import resume, start
from crux.workflow.tournament import priority_pairs
from tests.support import spec


class TournamentTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    async def test_debate_prioritizes_leaders_even_if_judges_agree(self):
        path, paused = await start(self.root, spec(), FakeAdapter(), pause_after=17)
        self.assertEqual(paused["status"], "paused")
        with self.assertRaisesRegex(ValueError, "completed"):
            await replay_run(path)
        _, final = await resume(path, FakeAdapter())
        self.assertEqual((final["status"], final["calls"]), ("succeeded", 20))
        self.assertEqual(len(final["matches"]), 4)
        first = final["matches"][:2]
        self.assertEqual({m[field] for m in first for field in ("candidate_a", "candidate_b")},
                         set(final["initial_ids"]))
        overview = read_json(path/"tasks/overview/1/request.json")["data"]
        self.assertEqual(overview["debates"], final["debates"])
        self.assertEqual(overview["matches"], final["matches"])
        self.assertEqual([len(g["similarities"]) for g in final["graphs"]], [6, 4])
        signals = pair_signals(final["graphs"])
        self.assertEqual(len(signals), 10)
        for schedule in final["schedules"]:
            for match in schedule["order"]:
                self.assertEqual(match["proximity"], signals[frozenset((match["a"], match["b"]))])
        self.assertEqual(len(final["debates"]), 1)
        debate = final["debates"][0]
        self.assertEqual(debate["trigger"], "top_ranked")
        self.assertEqual([t["role"] for t in debate["turns"]], ["challenge", "reply"])
        self.assertEqual({debate["candidate_a"], debate["candidate_b"]},
                         {v["id"] for v in debate["prior_standings"]})
        final_vote = read_json(path/f"tasks/{debate['judge']}/1/request.json")["data"]
        self.assertEqual(final_vote["turns"], debate["turns"])
        self.assertNotIn("id", final_vote["targets"]["A"])
        self.assertNotIn("standings", final_vote)
        self.assertNotIn("reviews", final_vote)
        for match in final["matches"]:
            task = path / "tasks" / match["id"] / "1" / "request.json"
            targets = str(read_json(task)["data"]["targets"])
            self.assertNotIn("generate-", targets)
            self.assertNotIn("evolve-", targets)
        self.assertEqual(sum(row["played"] for row in final["ranking"]["standings"]), 8)
        self.assertEqual(verify(path), final)
        events = (path / "events.jsonl").read_bytes()
        with patch.object(FakeAdapter, "invoke", side_effect=AssertionError):
            self.assertEqual((await replay_run(path))["new_calls"], 0)
        self.assertEqual((path / "events.jsonl").read_bytes(), events)
        (path / "debates/r1.json").write_bytes(b"{}")
        with self.assertRaisesRegex(ValueError, "changed artifact"):
            await replay_run(path)

    async def test_reserve_for_overview_and_early_stop(self):
        for cap, children in [(8, 0), (14, 1)]:
            path, result = await start(self.root, spec(limits={"max_agent_invocations": cap}), FakeAdapter())
            self.assertEqual(result["status"], "succeeded")
            self.assertEqual(result["debates"], [])
            self.assertEqual(result["matches"], [])
            self.assertEqual(result["calls"], cap)
            self.assertEqual(len(result["hypotheses"]), 4 + children)
            self.assertEqual((await replay_run(path))["recorded_calls"], cap)
            if not children:
                self.assertIn("不足", result["stop"])

    async def test_abstentions_do_not_award_points_or_invent_leaders(self):
        class Abstain(FakeAdapter):
            async def invoke(self, request, *, workdir):
                result = await super().invoke(request, workdir=workdir)
                if request.kind == "pairwise":
                    row = parse_json(result.body.decode())
                    row["judgment"]["winner"] = "abstain"
                    return Response(encode(row))
                return result

        path, result = await start(self.root, spec(), Abstain())
        self.assertEqual(result["ranking"]["pairs_judged"], 0)
        self.assertEqual(result["overview"]["unjudged"], [h["id"] for h in result["hypotheses"]])
        self.assertEqual(len(result["overview"]["abstentions"]), 4)
        self.assertIn("尚无有效裁决", (path/"report.md").read_text("utf-8"))
        self.assertEqual(sum(s["abstained"] for s in result["ranking"]["standings"]), 8)
        self.assertEqual((await replay_run(path))["debates"], 0)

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
            path, result = await start(self.root, spec(limits={"max_retries": 0}), Bad())
            self.assertEqual(result["status"], "failed")
            self.assertIn("invalid output", result["reason"])
            self.assertFalse((path/"tasks/M004").exists())

    async def test_different_predictions_survive_overlap(self):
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
        _, final = await start(self.root, spec(evolution={"max_rounds": 0}), Related())
        self.assertFalse(final["duplicates"])
        self.assertEqual(len(final["reviews"]), 12)
        self.assertIn(["H001", "H002"], final["graphs"][0]["clusters"])

    def test_nearby_priority_and_overlap_transitivity(self):
        links = [dict(source="H3", neighbor="H2", relation="overlap")]
        state = {"matches": [],
                 "ranking": {"standings": [dict(id="H1", elo=1200), dict(id="H2", elo=1200)]}}
        ids = ["H1", "H2", "H3"]
        signals = {frozenset(("H3", "H2")): {"relations": ["overlap"], "jaccard": 0.0},
                   frozenset(("H3", "H1")): {"relations": [], "jaccard": 0.9}}
        self.assertEqual(set(priority_pairs(ids, {"H3"}, state, 1, signals)[0]), {"H3", "H2"})
        links.append(dict(source="H1", neighbor="H2", relation="overlap"))
        self.assertEqual(clusters(ids, [{"links": links}]), [ids])

    def test_incremental_text_similarity_alone_never_merges_hypotheses(self):
        def idea(mechanism):
            return {"mechanism": mechanism, "testable_predictions": ["x"], "falsification_conditions": ["y"]}
        vertices = {"a": idea("bias control"), "b": idea("bias"), "c": idea("bias"), "d": idea("Z")}
        scores = similarities(vertices, {"c", "d"})
        self.assertEqual(len(scores), 5)
        self.assertEqual(scores[0], {"a": "a", "b": "c", "jaccard": 0.5})
        self.assertIn({"a": "b", "b": "c", "jaccard": 1.0}, scores)
        self.assertIn({"a": "c", "b": "d", "jaccard": None}, scores)
        self.assertEqual(clusters(list(vertices), [{"links": [], "similarities": scores}]),
                         [["a"], ["b"], ["c"], ["d"]])

    def test_first_matches_cover_newcomers_and_rematches_reverse_order(self):
        state = {"graphs": [], "matches": [], "ranking": {"standings": []}}
        for size in range(2, 12):
            ids = [f"H{i}" for i in range(size)]
            pairs = priority_pairs(ids, set(ids), state, 42, {})
            self.assertEqual(len({frozenset(p) for p in pairs}), size * (size - 1) // 2)
            for n in range(1, (size + 1) // 2 + 1):
                self.assertEqual(len({k for p in pairs[:n] for k in p}), min(size, 2*n))
        state["ranking"]["standings"] = [dict(id="H1", elo=1360), dict(id="H2", elo=1220),
                                         dict(id="H3", elo=1218)]
        self.assertEqual(set(priority_pairs(["H1", "H2", "H3"], set(), state, 2, {})[0]), {"H2", "H3"})
        state["matches"] = [dict(candidate_a="H2", candidate_b="H1")]
        self.assertEqual(priority_pairs(["H1", "H2"], set(), state, 2, {}), [("H1", "H2")])
