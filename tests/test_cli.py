"""Public entry points must work from outside the source tree, without a model."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import crux
from crux.files import read_json
from tests.test_contracts import EXAMPLE


class CommandTests(unittest.TestCase):
    def test_launch_recover_and_fail_closed(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)

            def cli(*args, expected=0):
                result = subprocess.run(
                    [sys.executable, "-m", "crux", *args], cwd=root, capture_output=True,
                    encoding="utf-8", timeout=30,
                    env=dict(os.environ, PYTHONUTF8="1", PYTHONPATH=str(Path(crux.__file__).parents[1])),
                )
                self.assertEqual(result.returncode, expected, result.stderr)
                self.assertNotIn("Traceback", result.stderr)
                return result.stdout

            inputs = [EXAMPLE / "research-goal.md", "--evidence", EXAMPLE / "evidence.json"]
            self.assertIn("3 条证据", cli("check", *inputs))
            cli("check", *inputs, "--project", "../outside", expected=2)
            self.assertFalse((root / "workspace").exists())
            self.assertIn("paused", cli("assess", *inputs, "--pause-after", "1"))
            run = next(root.glob("workspace/projects/pilot/runs/*"))
            self.assertIn("tasks/assess-domain/1/response.json", (run / "report.md").read_text("utf-8"))
            self.assertIn("succeeded", cli("resume", run))
            self.assertEqual(read_json(run / "summary.json")["backend"], "fake")
            self.assertIn("校验通过", cli("verify", run))
            (run / "report.md").write_bytes(b"changed")
            cli("verify", run, expected=2)
