import asyncio
from pathlib import Path
import tempfile
import unittest

from crux.config import prepare
from crux.engine import execute
from crux.reporting import publish
from crux.store import Store
from test_loop import ScriptedPeer
from test_science import DOC, proposal


class BaselinePeer(ScriptedPeer):
    def respond(self, call):
        if call.name == "single_revision":
            self.number += 1
            return {"proposal":proposal(f"solo-{self.number}"), "critique":"Check sampling error",
                    "notebook":"Shared draft and objection", "next_action":"test rival",
                    "query":"error"}
        return super().respond(call)


class Scaling(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)/"trial"
        self.cfg = {"goal":"Can we reduce errors?", "sources":[DOC],
                    "limits":{"initial":2, "max_ideas":3, "max_matches":3,
                              "workers":3, "debate_turns":3, "max_calls":55}}

    def test_single_investigator_keeps_its_notebook_without_tournament_or_extra_workers(self):
        self.cfg["limits"]["max_calls"] = 6
        Store.create(self.root, prepare(self.cfg, provider="fixture", mode="single"))
        peer = BaselinePeer()
        a = asyncio.run(execute(self.root, peer, steps=3))
        self.assertEqual(a["phase"], "paused")
        s = asyncio.run(execute(self.root, peer))
        self.assertEqual((s["phase"],s["used"]["calls"],peer.peak), ("completed",6,1))
        self.assertEqual([c.name for c in peer.calls], ["plan"]+["single_revision"]*5)
        self.assertIn("Shared draft", peer.calls[-1].prompt)
        self.assertIn("solo-4", peer.calls[-1].prompt)
        self.assertEqual(s["notebook"][-1]["proposal"]["title"], "solo-5")
        self.assertFalse(s["matches"] or s["edges"] or s["ideas"])
        with Store(self.root) as db:
            result = publish(db)
            self.assertEqual(result["traceable_citations"],5)
            self.assertIn("solo-5", (self.root/"report.md").read_text(encoding="utf-8"))

    def test_budget_points_are_drained_causal_and_cannot_change_after_resume(self):
        from crux.experiment import create, conduct, compare
        from crux.review.contracts import read
        create(self.root, self.cfg, "fixture", [2,24,55])
        team = BaselinePeer()
        first = asyncio.run(execute(self.root/"team", team, steps=9))
        self.assertEqual(first["series"][0]["used"]["calls"], 2)
        self.assertEqual(first["series"][0]["used"]["held"], 0)
        self.assertIsNone(first["series"][0]["selected"])
        first_point = first["series"][0]
        result = asyncio.run(conduct(self.root, team))
        self.assertEqual(result["phase"], "completed")
        self.assertEqual(result["arms"]["team"]["series"][0], first_point)
        self.assertEqual(result["arms"]["single"]["series"][-1]["used"]["calls"], 55)
        for arm in result["arms"].values():
            self.assertEqual(len(arm["series"]), 3)
            for x in arm["series"]:
                self.assertLessEqual(x["used"]["calls"],x["budget"])
                self.assertEqual(x["used"]["held"],0)
        blind = read(self.root/"blind.json")
        self.assertGreaterEqual(len(blind["questions"]),3)
        self.assertTrue(all(set(q)=={"id","A","B"} for q in blind["questions"]))
        self.assertEqual(compare(self.root),result)
        self.assertFalse(result["evaluated"])
        page = (self.root/"comparison.md").read_text(encoding="utf-8")
        self.assertIn("尚未收到",page)
        self.assertIn("单助手",page)
        self.assertIn("无法判断",page)
        prior = len(team.calls)
        asyncio.run(conduct(self.root, team))
        self.assertEqual(len(team.calls),prior)
        self.assertEqual(read(self.root/"blind.json"),blind)

    def test_cannot_adjust_benchmark_resources_or_use_changing_search_results(self):
        from crux.experiment import create
        for invalid in ([1], [10,10], [20,10], [5,999], [True,45]):
            with self.assertRaises(ValueError):
                create(self.root,self.cfg,"fixture",invalid)
            self.assertFalse(self.root.exists())
        with self.assertRaises(ValueError):
            create(self.root,{**self.cfg, "search":"crossref"},"fixture",[20,50])
        self.assertFalse(self.root.exists())

    def test_blind_ballots_bound_to_packet_and_reviewers(self):
        from crux.experiment import create, conduct, assess, compare
        from crux.review.contracts import read, write
        create(self.root, self.cfg, "fixture", [25,55])
        asyncio.run(conduct(self.root, BaselinePeer()))
        packet = read(self.root/"ballot-template.json")
        packet.update(reviewer="r1", kind="human")
        for answer in packet["answers"]:
            answer.update(choice="tie", reason="No distinguishing observation")
        path = self.root/"example.json"
        write(path,packet)
        a = assess(self.root,[path])
        self.assertEqual(a["reviewers"], {"human":1})
        self.assertTrue(compare(self.root)["evaluated"])
        page = (self.root/"comparison.md").read_text(encoding="utf-8")
        self.assertIn("人工评审",page)
        self.assertNotIn("尚未收到",page)
        self.assertEqual(assess(self.root,[path]),a)
        for i,bad in enumerate(({"packet_hash":"abc"}, {"answers":packet["answers"][:-1]},
                                {"kind":"automated"}, {"reviewer":"../r2"})):
            target = self.root/f"invalid{i}.json"
            write(target, {**packet, **bad})
            with self.assertRaises(ValueError):
                assess(self.root,[target])
        self.assertEqual(assess(self.root,[path]),a)
