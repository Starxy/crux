"""Exercise the installed research tasks from an empty tournament, without a model."""
import asyncio
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/co-scientist/scripts"))
from dispatcher import drive
from ledger import create, transaction, encode, decode
from research import Research, evolve, new_research
from tournament import admitted, ballot, book, contenders, calculator


STUDY = dict(goal="解释观测", criterion="留出预测", cases={"q": "阶跃"}, sources={"s": "读数为 6"})


def idea(label):
    return dict(title=label, claim=label + " claims", mechanism=label + " mechanism",
                prediction=label + " prediction", test="same test", falsifier="opposite sign",
                limitations="one setting", evidence=[dict(source="s", quote="读数", support="s")],
                forecasts=[dict(case_id="q", value=label)])


def review(verdict="admit"):
    return dict(verdict=verdict, premise="measured variable", check="control", objection="sparse",
                alternative="lag", change_if="negative control", evidence=[],
                issue="measurement", severity="minor", safety="clear")


def method_work(packet):
    fields = packet["schema"]["properties"]["work"]["properties"]
    return {key: {name: ["assumption"] if value["type"] == "array" else name + " checked"
                  for name, value in spec["properties"].items()} for key, spec in fields.items()}


class Fixture:
    name = "fixture"

    def __init__(self, *, votes=None, verdicts=None, relation="contrast"):
        self.votes = iter(votes or [])
        self.verdicts = verdicts or {}
        self.relation = relation
        self.packets = []
        self.count = 0

    def reply(self, packet):
        result = self.draft(packet)
        result.setdefault("safety", "clear")
        if "batch" in packet["schema"]["properties"]:
            result["batch"] = []
        if "uptake" in packet["schema"]["properties"]:
            result["uptake"] = dict(disposition="applied", reason="shared risk", effect="varied phase")
        return result

    def draft(self, packet):
        self.packets.append(packet)
        action, data = packet["action"], packet["inputs"]
        if action == "plan":
            return dict(question="goal", constraints="limits", comparison="truth", requirements=[], safety="clear",
                        queries=[], material_limits=[], task_type=data["study"].get("task_type", "analysis"),
                        routes=[dict(focus="fast", methods=["premises"]),
                                dict(focus="slow", methods=["debate"])], risks=["leakage"])
        if action == "discover":
            return dict(queries=[], leads=[], limitations="not found")
        if action == "generate":
            return dict(idea(data["route"]), work=method_work(packet))
        if action == "evolve":
            self.count += 1
            return dict(idea(f"child{self.count}"), change="new control", work=method_work(packet))
        if action == "decompose":
            return dict(questions=[dict(premise="assumed true", question=q,
                                        subject="necessary", expected="supports")
                                   for q in ("calibrated?", "reset?")])
        if action == "verify":
            status = "supports" if data["question"] == "calibrated?" else "unresolved"
            return dict(status=status, check="calibration", counterexample="low", limitations="rare",
                        evidence=[])
        if action in ("review", "full", "observation", "simulation", "recheck", "integrate"):
            result = review(self.verdicts.get(data["proposal"]["title"], "admit"))
            if action == "review":
                result.update(contribution=dict(kind="new_mechanism", source="none",
                                                reason="different", discriminator="pulse response"))
            if action == "integrate":
                result.update(assessment="second uncertain")
            if action == "full":
                result.update(scope="study", closest="none", increment="test", novelty="unresolved")
            if action == "observation":
                result.update(evidence=[dict(source="s", quote="读数", support="checked",
                                             claim="one reading", subject="necessary", conditions="single", relation="neutral")])
            if action == "simulation":
                result.update(mode="thought", positive="detect", negative="miss", artifact="not run")
            if action == "recheck":
                result.update(disposition="open", reason="more data needed")
                if "resolutions" in packet["schema"]["properties"]:
                    result["resolutions"] = []
            return result
        if action == "neighbors":
            return dict(edges=[dict(other=k, reason="check", score=5, relation=self.relation)
                               for k in data["others"]])
        if action in ("opening", "reply"):
            return {p: action + " " + item["proposal"]["claim"] for p, item in data["exhibits"].items()}
        if action == "vote":
            claims = [item["proposal"]["claim"] for item in data["exhibits"].values()]
            vote = "A" if claims[0] < claims[1] else "B"
            return dict(vote=next(self.votes, vote), reason="better test", weakness="falsify lag",
                        change_if="test fails")
        raise AssertionError(action)

    async def complete(self, packet):
        return self.reply(packet), dict(tokens=5, context=str(len(self.packets)))


class OneChild(Research):
    """Script the research decision so the test isolates the execution mechanics."""
    def select(self, tx, ready, active):
        return ready[0], {}

    def on_idle(self, tx):
        r = tx.s["research"]
        leaders = contenders(self.table(r))
        if leaders and len(r["ideas"]) == 2:
            evolve(tx, leaders, "explain failure")
        else:
            tx.s["phase"] = "complete"


class Matches(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.folder = Path(work.name) / "研究 状态"
        self.flow = OneChild()
        create(self.folder, dict(workers=2, limit=32, study=STUDY, points=[6, 10]))

    def run_fixture(self, worker):
        result = asyncio.run(drive(self.folder, self.flow, worker))
        with transaction(self.folder, write=False) as tx:
            snap = tx.snapshot()
        self.assertEqual(result["status"], "complete", result)
        return snap["state"]["research"], snap

    def test_empty_bracket_to_swapped_debate_to_independent_child(self):
        worker = Fixture()
        r, snap = self.run_fixture(worker)
        self.assertEqual(len(r["matches"]), 2)
        parent, child = r["matches"]
        self.assertEqual(len(snap["samples"][0]["standings"]["matches"]), 0)
        first = snap["samples"][1]["standings"]["groups"][0]
        self.assertEqual([p["elo"] for p in first], [1212, 1188])
        self.assertEqual([p["games"] for p in first], [1, 1])
        self.assertEqual(len(r["edges"]), 3)
        self.assertEqual(len(r["reviews"]), 3)
        winner, kid = parent["outcome"]["winner"], "H000003"
        self.assertIn(kid, child["pair"])
        self.assertEqual(r["ideas"][kid]["parents"], [winner])
        self.assertEqual(r["ideas"][winner], snap["samples"][1]["ideas"][winner])
        self.assertEqual(len(book(r)["matches"]), 2)
        self.assertEqual(self.flow.table(r)["coverage"]["scored_pairs"], 2)
        self.assertEqual(r["ideas"][winner]["proposal"]["title"], "fast")
        self.assertTrue(12 < abs(child["outcome"]["delta_first"]) < 13)
        evolution = next(p for p in worker.packets if p["action"] == "evolve")
        self.assertIn("falsify lag", encode(evolution["inputs"]["critiques"]))
        votes = [p["inputs"] for p in worker.packets if p["action"] == "vote"]
        for p in worker.packets:
            if p["action"] == "generate":
                self.assertNotIn("routes", p["inputs"]["plan"])
        self.assertEqual(len(votes), 4)
        for ab, ba in (votes[:2], votes[2:]):
            self.assertEqual(list(ba["exhibits"]), ["A", "B"])
            self.assertEqual(ab["exhibits"]["A"], ba["exhibits"]["B"])
            self.assertEqual(decode(encode(ba))["exhibits"]["A"], ab["exhibits"]["B"])
            self.assertIn("reply", ab["exhibits"]["B"])
            self.assertNotIn("H0000", encode(ab))
            self.assertEqual(set(ab), {"study", "exhibits"})
        self.assertEqual(snap["status"]["usage"]["calls"], 17)

    def test_remove_free_text_provenance_without_changing_source_quotes(self):
        r, _ = self.run_fixture(Fixture())
        a = r["ideas"]["H000001"]["proposal"]
        a["title"] = "比例响应（候选 1，研究者原案）"
        a["evidence"][0]["quote"] = "H000003"
        r["reviews"]["H000001"][0]["result"]["premise"] = "候选 1 主张，原案的 H000002 路线"
        exhibits = ballot(r, r["matches"][0], False)
        self.assertNotIn("候选 1", encode(exhibits))
        self.assertNotIn("原案", encode(exhibits))
        self.assertNotIn("H000002", encode(exhibits))
        self.assertEqual(exhibits["A"]["proposal"]["evidence"][0]["quote"], "H000003")
        self.assertIn("研究者原案", a["title"])

    def test_dispute_never_triggers_a_false_winner(self):
        r, _ = self.run_fixture(Fixture(votes=["A", "A"]))
        self.assertEqual(r["matches"][0]["outcome"]["status"], "disputed")
        self.assertEqual(self.flow.table(r)["groups"], [])
        self.assertEqual(len(r["ideas"]), 2)

    def test_abstention_and_withdrawal_remove_only_affected_live_scores(self):
        r, _ = self.run_fixture(Fixture(votes=["A", "B", "abstain", "A", "B", "abstain"]))
        self.assertEqual(r["matches"][1]["outcome"]["status"], "abstain")
        self.assertEqual(self.flow.table(r)["coverage"]["scored_pairs"], 1)
        r["reviews"]["H000001"].append(dict(result=review("reject")))
        self.assertEqual(self.flow.table(r)["coverage"]["scored_pairs"], 0)
        self.assertEqual(len(r["matches"]), 3)  # Still unrated, child tries its other opponent.
        self.assertEqual(r["matches"][0]["outcome"]["winner"], "H000001")

    def test_no_scoring_for_unreviewed_rejected_or_identical_versions(self):
        r, _ = self.run_fixture(Fixture(relation="duplicate"))
        self.assertEqual(r["matches"], [])
        self.assertEqual(admitted(r)[1], {"H000002": "H000001"})
        r["reviews"]["H000001"][-1]["result"]["verdict"] = "reject"
        self.assertEqual(admitted(r), (["H000002"], {}))
        r["reviews"].clear()
        self.assertEqual(admitted(r), ([], {}))

    def test_review_veto_blocks_match(self):
        r, _ = self.run_fixture(Fixture(verdicts={"slow": "revise"}))
        self.assertEqual(r["matches"], [])
        self.assertEqual(admitted(r)[0], ["H000001"])

    def test_neighbor_assessments_change_the_scheduled_opponent(self):
        r = new_research(STUDY)
        for key in "ABC":
            r["ideas"][key] = dict(proposal=idea(key))
            r["reviews"][key] = [dict(result=review())]
        r["edges"] = [dict(pair=list(p), score=n, reason="r", relation="contrast")
                      for p, n in zip(("AB", "BC", "AC"), (2, 4, 5))]
        self.assertEqual(self.flow.frontier(r)["pair"], ["A", "C"])
        r["edges"][2]["score"] = 1
        self.assertEqual(self.flow.frontier(r)["pair"], ["B", "C"])
        r["edges"][1]["relation"] = "unrelated"
        self.assertEqual(self.flow.frontier(r)["pair"], ["A", "B"])

    def test_modified_calculator_is_not_executed(self):
        directory = self.folder / "co-scientist-ranking/scripts"
        directory.mkdir(parents=True)
        (directory / "elo.py").write_text("raise RuntimeError()", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "incompatible calculator"):
            calculator("ranking", self.folder)

    def test_delayed_generator_does_not_block_review(self):
        class Slow(Fixture):
            released = asyncio.Event()

            async def complete(self, packet):
                if packet["inputs"].get("route") == "slow":
                    await asyncio.wait_for(self.released.wait(), timeout=2)
                if packet["action"] == "review":
                    self.released.set()
                return await super().complete(packet)

        r, snap = self.run_fixture(Slow())
        self.assertEqual(len(r["matches"]), 2)
        fast_review, slow = snap["calls"][3], snap["calls"][2]
        self.assertEqual(fast_review["packet"]["action"], "review")
        self.assertLess(fast_review["ended"], slow["ended"])
