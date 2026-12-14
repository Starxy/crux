"""Public entry points must work without a key, a service or the current working directory."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class OfflineCommands(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="crux cli ")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.goal = ROOT/"examples"/"evaluator.json"

    def cli(self, *args, code=0):
        env = {"PYTHONPATH":str(ROOT), **{k:v for k,v in os.environ.items()
                                          if k.upper() in {"SYSTEMROOT","WINDIR","TEMP","TMP","PATH"}}}
        result = subprocess.run([sys.executable,"-B","-X","utf8","-m","crux", *args],cwd=self.root,
                                stdin=subprocess.DEVNULL, env=env, capture_output=True,
                                encoding="utf-8",timeout=25)
        self.assertEqual(result.returncode,code, result.stderr)
        return json.loads(result.stdout) if code == 0 else result.stderr

    def test_prepare_status_report_and_missing_key(self):
        base = ("start",self.goal,"--out","first study","--provider","openai","--prepare-only")
        self.assertEqual(self.cli(*base)["phase"], "ready")
        self.cli(*base, code=2)
        self.assertIn("OPENAI_API_KEY", self.cli("resume","first study", code=2))
        self.assertIn("interactive terminal", self.cli("resume","first study","--ask-key",code=2))
        self.assertEqual(self.cli("status","first study")["used"]["calls"],0)
        self.assertEqual(self.cli("report","first study")["calls"],0)
        self.assertEqual(self.cli("audit","first study")["tasks"],0)
        self.assertTrue((self.root/"first study"/"report.md").is_file())

    def test_offline_paired_commands_agree_on_study_and_budget(self):
        base = ("benchmark",self.goal,"--out","pair","--calls","8,28",
                "--provider","codex","--prepare-only")
        self.assertEqual(self.cli(*base)["limits"]["max_calls"],28)
        self.assertFalse(self.cli("compare","pair")["evaluated"])
        state = self.cli("status","pair")
        self.assertEqual([state[k]["mode"] for k in ("team","single")],["team","single"])
        self.cli("pause","pair")
        self.assertTrue((self.root/"pair"/"team"/"PAUSE").exists())
        self.assertTrue((self.root/"pair"/"single"/"PAUSE").exists())
        self.cli("extend","pair/team","--max-calls","100","--note","test",code=2)
