"""Pin reusable text independently of the development checkout and local PDFs."""

import hashlib
import json
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent / ".agents" / "skills"


class PaperExamples(unittest.TestCase):
    def test_source_and_module_index(self):
        entries = json.loads((HERE / "paper_prompts.json").read_text(encoding="utf-8"))
        self.assertEqual(len(entries), 18)
        self.assertEqual(sum(row["note"] == "8" for row in entries.values()), 10)
        self.assertEqual({p.stem for p in ROOT.glob("*/references/paper/*.txt")}, set(entries))
        for name, row in entries.items():
            with self.subTest(example=name):
                references = ROOT / ("co-scientist-" + row["role"]) / "references"
                original = references / "paper" / (name + ".txt")
                self.assertEqual(hashlib.sha256(original.read_bytes()).hexdigest(), row["sha256"])
                index = (references / "prompts.md").read_text(encoding="utf-8")
                self.assertIn(f"(paper/{name}.txt)", index)
                self.assertIn("creativecommons.org/licenses/by/4.0/", index)
                self.assertRegex(row["pages"], r"^\d+(?:-\d+)?$")
