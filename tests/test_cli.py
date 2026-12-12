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
            default = cli("check", *inputs)
            self.assertIn("3 条证据", default)
            self.assertIn("多智能体", default)
            config = root / "config.json"
            original = '{"agent_mode":"single"}'
            config.write_text(original, encoding="utf-8")
            preview = cli("check", *inputs, "--config", config)
            self.assertIn("单智能体", preview)
            self.assertIn("含重试最多调用 2 次", preview)
            self.assertIn("3 个视角", default)
            self.assertIn("多智能体", cli("check", *inputs, "--config", config, "--agent-mode", "multi"))
            cli("check", *inputs, "--mode", "unknown", expected=2)
            cli("check", *inputs, "--project", "../outside", expected=2)
            self.assertFalse((root / "workspace").exists())
            self.assertIn("paused", cli("assess", *inputs, "--config", config, "--mode", "multi",
                                        "--pause-after", "1"))
            self.assertEqual(config.read_text(encoding="utf-8"), original)
            run = next(root.glob("workspace/projects/pilot/runs/*"))
            self.assertIn("tasks/assess-domain/1/response.json", (run / "report.md").read_text("utf-8"))
            cli("resume", run, "--mode", "single", expected=2)
            self.assertIn("succeeded", cli("resume", run))
            self.assertEqual(read_json(run / "summary.json")["agent_mode"], "multi")
            self.assertEqual(read_json(run / "summary.json")["backend"], "fake")
            self.assertIn("校验通过", cli("verify", run))
            (run / "report.md").write_bytes(b"changed")
            cli("verify", run, expected=2)
