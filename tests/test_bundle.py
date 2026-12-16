"""Each skill can be installed alone, including the Co-Scientist entry point."""

import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SOURCE = Path(__file__).resolve().parents[1] / "skills"
SKILLS = sorted(p.name for p in SOURCE.glob("*") if p.is_dir())


class PortableBundleTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name).resolve()
        self.root = self.work / "技能 目录"
        self.assertTrue(SKILLS, "No public skills under skills/<name>/")
        for name in SKILLS:
            shutil.copytree(SOURCE / name, self.root / name, symlinks=True)

    def reachable(self, directory):
        pending = [directory / "SKILL.md", *directory.glob("agents/openai.yaml")]
        visited = set()
        while pending:
            path = pending.pop()
            if path in visited:
                continue
            visited.add(path)
            self.assertTrue(path.is_relative_to(directory), path)
            self.assertTrue(path.is_file(), path)
            if path.suffix == ".md":
                for link in re.findall(r"\]\(([^)]+)\)", path.read_text(encoding="utf-8")):
                    if link.startswith(("https://", "http://", "#")):
                        continue
                    relative = link.partition("#")[0]
                    self.assertNotRegex(relative, r"^(?:[a-zA-Z][\w+.-]*:|[/\\])")
                    self.assertNotIn("\\", relative)
                    target = (path.parent / relative).resolve()
                    pending.append(target)
        return visited

    def test_co_scientist_offers_the_six_modules_by_name(self):
        entry = (self.root / "co-scientist" / "SKILL.md").read_text(encoding="utf-8")
        for role in ("generation", "reflection", "proximity", "ranking", "evolution", "meta-review"):
            name = f"co-scientist-{role}"
            self.assertIn(name, entry)
            self.assertTrue((self.root / name / "SKILL.md").is_file())
            policy = self.root / name / "agents/openai.yaml"
            self.assertRegex(policy.read_text(encoding="utf-8"),
                             r"(?m)^policy:\n(?: .+\n)* +allow_implicit_invocation: false$")
        entry_policy = self.root / "co-scientist/agents/openai.yaml"
        if entry_policy.exists():
            self.assertNotIn("allow_implicit_invocation: false", entry_policy.read_text(encoding="utf-8"))

    def test_every_skill_can_reach_its_resources_when_installed_alone(self):
        for name in SKILLS:
            with self.subTest(skill=name):
                directory = self.root / name
                required = {p for p in directory.rglob("*") if p.is_file()
                            and "__pycache__" not in p.parts}
                self.assertEqual(self.reachable(directory), required)

    def test_names_and_descriptions_survive_copy(self):
        for name in SKILLS:
            with self.subTest(skill=name):
                text = (self.root / name / "SKILL.md").read_text(encoding="utf-8")
                self.assertRegex(name, r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
                self.assertLessEqual(len(name), 64)
                self.assertTrue(text.startswith("---\n"))
                header, body = text[4:].split("\n---\n", 1)
                self.assertIn(f"name: {name}", header.splitlines())
                self.assertRegex(header, r"(?m)^description: \S.+$")
                self.assertRegex(body, r"(?m)^# \S")

    def test_co_scientist_does_not_require_published_prompt_excerpts(self):
        # This regression concerns the early Co-Scientist distribution only.
        for path in self.root.rglob("*"):
            if not path.is_file() or "__pycache__" in path.parts:
                continue
            name = path.relative_to(self.root).parts[0]
            if name != "co-scientist" and not name.startswith("co-scientist-"):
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
