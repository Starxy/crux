import tempfile
import unittest
from pathlib import Path

from crux.adapters.base import Response
from crux.adapters.fake import FakeAdapter
from crux.files import encode, parse_json, read_json
from crux.literature.retrieval import load_library, search
from crux.workflow.replay import replay_run
from crux.workflow.runner import start
from tests.support import EXAMPLE, invoke, small


class ReadSource(FakeAdapter):
    def __init__(self, forged=False):
        self.forged = forged

    async def invoke(self, request, *, workdir):
        response = await super().invoke(request, workdir=workdir)
        if request.role != "full":
            return response
        data = parse_json(response.body.decode())
        check = data["reviews"][0]["passage_checks"][0]
        check["relation"] = "support"
        data["reviews"][0]["observations"].append({
            "source": "passage", "source_id": check["passage_id"],
            "phenomenon": "synthetic fixture", "comparative_explanation": "comparison",
        })
        if self.forged:
            check["excerpt"] = "Missing text not present in this document."
        return Response(encode(data))


class LibraryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        catalog = self.root / "catalog.json"
        catalog.write_bytes(encode([{"title": "Fixture A", "arxiv": "2501.01234v1",
                                     "authors": ["Fixture Author"]}]))
        (self.root/"paper.md").write_text("Fixture A\n\nPairwise debate on synthetic statements.")
        selection = self.root/"screen.json"
        selection.write_bytes(encode([{"work": "S001", "hit": "R001", "decision": "include",
                                       "reason": "retrieval test", "file": "paper.md"}]))
        results = self.root/"results"
        invoke("literature", "search", results, "--catalog", catalog, "--query", "fixture")
        self.library = self.root/"library"
        invoke("literature", "collect", results, selection, self.library, "--documents", self.root)

    async def test_screened_passages_only_and_immutable_replay(self):
        with self.assertRaises(ValueError):
            load_library(self.library, "0"*64)
        library = load_library(self.library)
        self.assertEqual(search(library, ["notfound"]), {})
        self.assertEqual(list(search(library, ["DEBATE"])), ["S001-P0002"])
        goal = EXAMPLE / "research-goal.md"
        self.assertIn("2 段正文", invoke("check", goal, "--library", self.library))
        invoke("check", goal, "--library-sha256", library.manifest_sha256, expected=2)
        setup = small(with_evidence=False)
        setup.library = library
        path, result = await start(self.root, setup, ReadSource())
        self.assertEqual(result["decisions"][0]["outcome"], "eligible")
        self.assertIn("待人工核实", result["decisions"][0]["rationale"])
        self.assertIn("观测 S001-P0002", (path/"report.md").read_text("utf-8"))
        leads = result["overview"]["directions"][0]["research_contacts"]
        self.assertEqual(leads[0]["authors"], ["Fixture Author"])
        self.assertEqual(leads[0]["passage_id"], "S001-P0002")
        self.assertEqual(leads[0]["review_id"], "r0-full-H001")
        for file in path.glob("tasks/*/1/request.json"):
            self.assertNotIn("Fixture Author", file.read_text("utf-8"))
        self.assertNotIn("passages", read_json(path/"tasks/r0-initial/1/request.json")["data"])
        self.assertIn("S001-P0002", read_json(path/"tasks/r0-full/1/request.json")["data"]["passages"])
        (self.library/"documents.json").write_bytes(b"{}")
        with self.assertRaises(ValueError):
            load_library(self.library)
        self.assertEqual((await replay_run(path))["new_calls"], 0)

    async def test_wrong_excerpt_or_background_does_not_qualify(self):
        setup = small(with_evidence=False, limits={"max_retries": 0})
        setup.library = load_library(self.library)
        _, failed = await start(self.root, setup, ReadSource(forged=True))
        self.assertEqual(failed["status"], "failed")
        self.assertIn("excerpt absent", failed["reason"])
        _, result = await start(self.root, setup, FakeAdapter())
        self.assertEqual(result["decisions"][0]["outcome"], "blocked")
        curated = small()
        curated.library = setup.library
        for row in curated.inputs.evidence:
            row.polarity = "context"
        _, result = await start(self.root, curated, ReadSource())
        self.assertEqual(result["decisions"][0]["outcome"], "blocked")
