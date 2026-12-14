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
