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
SKILLS = [ENTRY] + [f"{ENTRY}-{role}" for role in ROLES]


class PortableBundleTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name).resolve()
        self.root = self.work / "技能 目录"
        for name in SKILLS:
            shutil.copytree(SOURCE / name, self.root / name, symlinks=True)

    def reachable(self, directory):
        pending = [directory / "SKILL.md"]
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
                    relative = link.partition("#")[0]
                    self.assertNotRegex(relative, r"^(?:[a-zA-Z][\w+.-]*:|[/\\])")
                    self.assertNotIn("\\", relative)
                    target = (path.parent / relative).resolve()
                    if owner != ENTRY:
                        self.assertTrue(target.is_relative_to(self.root / owner), link)
                    pending.append(target)
        return visited

    def test_entry_leads_to_each_role_and_its_local_resources(self):
        self.assertEqual({p.parent.name for p in SOURCE.glob("*/SKILL.md")}, set(SKILLS))
        required = {p for p in self.root.rglob("*") if p.is_file()
                    and "__pycache__" not in p.parts}
        self.assertEqual(self.reachable(self.root / ENTRY), required)

    def test_roles_can_reach_all_their_resources_without_the_main_skill(self):
        for name in SKILLS[1:]:
            with self.subTest(skill=name):
                directory = self.root / name
                required = {p for p in directory.rglob("*") if p.is_file()
                            and "__pycache__" not in p.parts}
                self.assertEqual(self.reachable(directory), required)

    def test_names_and_descriptions_survive_copy(self):
        for name in SKILLS:
            with self.subTest(skill=name):
                text = (self.root / name / "SKILL.md").read_text(encoding="utf-8")
                self.assertTrue(text.startswith("---\n"))
                header, body = text[4:].split("\n---\n", 1)
                self.assertIn(f"name: {name}", header.splitlines())
                self.assertRegex(header, r"(?m)^description: \S.+$")
                self.assertRegex(body, r"(?m)^# \S")

    def test_instructions_do_not_require_published_prompt_excerpts(self):
        # Researchers' own references belong to the study, not the installation.
        for path in self.root.rglob("*"):
            if not path.is_file() or "__pycache__" in path.parts:
                continue
            with self.subTest(path=path.relative_to(self.root)):
                self.assertNotIn("paper", path.relative_to(self.root).parts)
                self.assertNotEqual(path.suffix.lower(), ".pdf")
                if path.suffix.lower() in {".md", ".txt"}:
                    self.assertNotRegex(
                        path.read_text(encoding="utf-8"),
                        r"(?i)\bnote\s*[89]\b|9\.[1-5]\s*原文|\.pdf\b|MOESM\d|"
                        r"s41586-026-10644|references/paper/|"
                        r"\{(?:idea_attributes|reviews_overview)\}",
                    )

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
