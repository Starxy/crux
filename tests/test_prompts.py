"""Pin reusable text independently of the development checkout and local PDFs."""

import hashlib
import json
import shutil
import subprocess
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent / ".agents" / "skills"
PDF = HERE.parent / "references/papers/Co-Scientist-Supplementary.pdf"
PDF_DIGEST = "e5595509a10da6e4d24c7df399d0f60e922d628cf1647df3880f8b0ba1c93fbc"
MANIFEST = json.loads((HERE / "paper_prompts.json").read_text(encoding="utf-8"))


class PaperExamples(unittest.TestCase):
    def test_source_and_module_index(self):
        self.assertEqual(len(MANIFEST), 18)
        self.assertEqual(sum(row["note"] == "8" for row in MANIFEST.values()), 10)
        self.assertEqual({p.stem for p in ROOT.glob("*/references/paper/*.txt")}, set(MANIFEST))
        for name, row in MANIFEST.items():
            with self.subTest(example=name):
                references = ROOT / ("co-scientist-" + row["role"]) / "references"
                original = references / "paper" / (name + ".txt")
                self.assertEqual(hashlib.sha256(original.read_bytes()).hexdigest(), row["sha256"])
                index = (references / "prompts.md").read_text(encoding="utf-8")
                self.assertIn(f"(paper/{name}.txt)", index)
                self.assertIn("creativecommons.org/licenses/by/4.0/", index)
                self.assertRegex(row["pages"], r"^\d+(?:-\d+)?$")

    @unittest.skipUnless(PDF.is_file() and shutil.which("pdftotext"),
                         "optional source check needs the supplement and pdftotext")
    def test_preserved_text_matches_the_cited_pages_ignoring_whitespace(self):
        self.assertEqual(hashlib.sha256(PDF.read_bytes()).hexdigest(), PDF_DIGEST)
        pages = subprocess.check_output(
            ["pdftotext", "-enc", "UTF-8", str(PDF), "-"], timeout=30
        ).decode("utf-8").split("\f")
        for name, row in MANIFEST.items():
            with self.subTest(example=name, pages=row["pages"]):
                bounds = [int(n) for n in row["pages"].split("-")]
                source = "".join(pages[bounds[0] - 1:bounds[-1]])
                original = ROOT / ("co-scientist-" + row["role"]) / "references/paper" / (name + ".txt")
                excerpt = original.read_text(encoding="utf-8")
                self.assertIn("".join(excerpt.split()), "".join(source.split()))
