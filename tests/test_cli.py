"""Public entry points must work from outside the source tree, without a model."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import crux
from crux.files import read_json
from tests.support import EXAMPLE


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
            default = cli("check", *inputs)
            self.assertIn("3 条证据", default)
            self.assertIn("Co-Scientist", default)
            help_text = cli("--help")
            for name in ("assess", "paper", "experiment", "design", "verify-plan", "blind", "skills"):
                self.assertNotIn(name, help_text)
            config = root / "config.json"
            original = '{"evolution":{"max_rounds":0}}'
            config.write_text(original, encoding="utf-8")
            preview = cli("check", *inputs, "--config", config)
            self.assertIn("演化 0 轮", preview)
            cli("check", *inputs, "--mode", "single", expected=2)
            cli("check", *inputs, "--project", "../outside", expected=2)
            self.assertFalse((root / "workspace").exists())
            self.assertIn("paused", cli("ideate", *inputs, "--config", config,
                                        "--pause-after", "1"))
            self.assertEqual(config.read_text(encoding="utf-8"), original)
            run = next(root.glob("workspace/projects/pilot/runs/*"))
            self.assertIn("tasks/plan/1/response.json", (run / "report.md").read_text("utf-8"))
            cli("resume", run, "--mode", "single", expected=2)
            self.assertIn("succeeded", cli("resume", run))
            self.assertEqual(read_json(run / "summary.json")["workflow"], "ideate")
            self.assertEqual(read_json(run / "summary.json")["backend"], "fake")
            self.assertIn("校验通过", cli("verify", run))
            self.assertIn("succeeded", cli("baseline", run))
            solo = next(path for path in root.glob("workspace/projects/pilot/runs/*") if path != run)
            self.assertIn('"calls_matched": true', cli("compare", solo, run))
            self.assertIn('"new_calls": 0', cli("replay", solo))
            cli("baseline", solo, expected=2)
            (run / "report.md").write_bytes(b"changed")
            cli("verify", run, expected=2)
