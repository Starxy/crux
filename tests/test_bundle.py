"""The seven installed directories must be usable without the checkout."""

import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SOURCE = Path(__file__).resolve().parents[1] / ".agents" / "skills"
ENTRY = "co-scientist"
ROLES = ("generation", "reflection", "proximity", "ranking", "evolution", "meta-review")


class PortableBundleTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name).resolve()
        self.root = self.work / "技能 目录"
        for name in [ENTRY] + [f"{ENTRY}-{role}" for role in ROLES]:
            shutil.copytree(SOURCE / name, self.root / name, symlinks=True)

    def test_entry_leads_to_each_role_and_its_local_resources(self):
        pending = [self.root / ENTRY / "SKILL.md"]
        visited = set()
        while pending:
            path = pending.pop()
            if path in visited:
                continue
            visited.add(path)
            self.assertTrue(path.is_relative_to(self.root), path)
            self.assertTrue(path.is_file(), path)
            if path.suffix == ".md":
                owner = path.relative_to(self.root).parts[0]
                for link in re.findall(r"\]\(([^)]+)\)", path.read_text(encoding="utf-8")):
                    if link.startswith(("https://", "http://", "#")):
                        continue
                    target = (path.parent / link.partition("#")[0]).resolve()
                    if owner != ENTRY:
                        self.assertTrue(target.is_relative_to(self.root / owner), link)
                    pending.append(target)
        # A prompt or script in the exported tree is only useful if its owner links to it.
        required = {p for p in self.root.rglob("*") if p.is_file()
                    and p.suffix in {".md", ".txt", ".py", ".json"}}
        self.assertEqual(visited, required)
        self.assertEqual(len([p for p in visited if p.suffix == ".txt"]), 18)

    def test_proximity_example_distinguishes_shared_test_from_different_predictions(self):
        proximity = self.root / "co-scientist-proximity"
        result = subprocess.run(
            [sys.executable, "-I", "-S", str(proximity / "scripts/proximity.py"),
             str(proximity / "assets/pool.json")],
            cwd=self.work, capture_output=True, text=True, encoding="utf-8", check=True,
        )
        report = json.loads(result.stdout)
        self.assertEqual(report["nodes"], ["H2", "H6", "H7"])
        self.assertEqual(len(report["edges"]), 3)
        edge = report["edges"][0]
        self.assertEqual(edge["pair"], ["H2", "H6"])
        self.assertEqual(edge["fields"]["test"], 1)
        self.assertLess(edge["fields"]["prediction"], 1)
        self.assertEqual(edge["review"]["relation"], "contrast")
        self.assertEqual(report["families"], [["H2", "H6"], ["H7"]])

    def test_ranking_example_runs_from_another_directory_without_site_packages(self):
        ranking = self.root / "co-scientist-ranking"
        result = subprocess.run(
            [sys.executable, "-I", "-S", str(ranking / "scripts/elo.py"),
             str(ranking / "assets/tournament.json")],
            cwd=self.work, capture_output=True, text=True, encoding="utf-8", check=True,
        )
        report = json.loads(result.stdout)
        self.assertEqual([(r["id"], r["elo"]) for r in report["groups"][0]],
                         [("H1", 1212), ("H2", 1188)])
        self.assertEqual(report["unrated"], ["H3"])
        self.assertEqual(report["coverage"], {"scored_pairs": 1, "possible_pairs": 3})
