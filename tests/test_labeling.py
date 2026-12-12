"""Only public material is needed by a reviewer. All input here is synthetic."""

import io
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from crux.adapters.fake import FakeAdapter
from crux.blind import export_blind, score_blind
from crux.cli import main
from crux.files import encode, read_json
from crux.workflow.runner import start
from tests.test_assessment import spec


class LabelTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.packet = self.root / "packet"
        self.public = self.root / "handout"
        self.output = self.root / "answers/R01.json"
        settings = spec("baseline", generation={"workers": 1, "ideas_per_worker": 3})
        self.run, _ = await start(self.root, settings, FakeAdapter())
        self.sha = export_blind([self.run], self.packet)
        shutil.copytree(self.packet / "review", self.public)

    def label(self, inputs, expected=0, reviewer="R01"):
        with (patch("builtins.input", side_effect=inputs),
              redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err):
            status = main(["label", str(self.public), str(self.output), "--reviewer", reviewer])
        self.assertEqual(status, expected, err.getvalue())
        return out.getvalue() + err.getvalue()

    async def test_pause_resume_with_skipped_and_uncertain_pairs(self):
        preview = self.label(["q"])
        self.assertIn("0 / 3", preview)
        self.assertNotIn(self.run.name, preview)
        self.assertNotIn("H001", preview)
        self.assertFalse(self.output.exists())
        self.assertIn("1 / 3", self.label(["9", "1", "模拟重复", "", "q"]))
        first = read_json(self.output)
        self.assertEqual(first["pairs"][0]["label"], "duplicate")
        self.assertEqual(first["pairs"][0]["reason"], "模拟重复")
        final = self.label(["2", "模拟不同观测", "3", ""])
        self.assertNotIn("待复核　C001 和 C002", final)
        self.assertIn("3 / 3", final)
        saved = self.output.read_bytes()
        self.label([])
        self.assertEqual(self.output.read_bytes(), saved)
        report = score_blind([self.run], self.packet, self.output, self.sha)
        self.assertEqual(report["reviewer"], "R01")
        self.assertEqual([p["label"] for p in report["pairs"]], ["duplicate", "distinct", "unsure"])
        self.assertTrue(all(p["label"] is None for p in read_json(self.public / "labels.json")["pairs"]))

    async def test_interruption_does_not_invent_an_answer_or_drop_prior_work(self):
        result = self.label(["2", "test", "3", EOFError()])
        self.assertIn("1 / 3", result)
        before = self.output.read_bytes()
        self.label([KeyboardInterrupt()], 130)
        self.assertEqual(before, self.output.read_bytes())
        self.assertIn("different reviewer", self.label([], 2, "R02"))
        self.assertEqual(before, self.output.read_bytes())

    async def test_modified_packets_and_incomplete_templates_are_rejected(self):
        labels = self.public / "labels.json"
        blank = labels.read_bytes()
        data = read_json(labels)
        data["pairs"].pop()
        labels.write_bytes(encode(data))
        self.assertIn("blank review template", self.label([], 2))
        labels.write_bytes(blank)
        (self.public / "materials.md").write_bytes(b"altered")
        self.assertIn("materials changed", self.label([], 2))
        self.assertFalse(self.output.exists())

    async def test_do_not_replace_an_unrelated_or_concurrently_modified_file(self):
        self.label(["1", "first", "q"])
        changed = b'{"unrelated": true}'

        def modify(prompt):
            self.output.write_bytes(changed)
            return "1"

        self.assertIn("changed during review", self.label(modify, 2))
        self.assertEqual(self.output.read_bytes(), changed)
        self.label([], 2)
        self.assertEqual(self.output.read_bytes(), changed)
