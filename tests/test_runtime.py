"""Launch the installed CLI from a different working directory and verify the audit trail."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / "skills"
sys.path.insert(0, str(SOURCE / "co-scientist/scripts"))
from ledger import encode
from test_supervisor import Scripted
from test_tournament import STUDY


class CliTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name) / "工作 空间"
        self.root = self.work / "installed"
        shutil.copytree(SOURCE, self.root)
        self.cli = self.root / "co-scientist/scripts/runtime.py"
        self.folder = "课题"

    def cli_run(self, cmd, *args, data=None, success=True):
        base = [sys.executable, "-I", "-S", str(self.cli), cmd]
        if cmd != "doctor":
            base.append(self.folder)
        result = subprocess.run([*base, *args], input=encode(data) if data else None, text=True,
                                capture_output=True, cwd=self.work, timeout=20, encoding="utf-8")
        if success:
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout) if result.stdout else None
        self.assertNotEqual(result.returncode, 0)
        return result.stderr

    def test_host_exchange_control_and_no_automatic_model_requests(self):
        self.assertEqual(self.cli_run("doctor")["model_calls"], 0)
        self.cli_run("start", "--goal", "test", success=False)
        self.assertFalse((self.work / self.folder).exists())
        command = ("init", "--study", "-", "--calls", "2", "--at", "1")
        initial = self.cli_run(*command, data=STUDY)
        self.assertEqual(initial["usage"]["calls"], 0)
        self.cli_run(*command, data=STUDY, success=False)
        self.cli_run("pause")
        self.assertIsNone(self.cli_run("claim", "--worker", "a")["task"])
        self.cli_run("resume")
        task = self.cli_run("claim", "--worker", "a")["task"]
        self.assertIn("name: co-scientist", task["prompt"])
        answer = Scripted().reply(task["packet"])
        response = dict(ticket=task["ticket"], result=answer, receipt={"context": "ctx"})
        invalid = dict(response, result={"bad": True})
        self.cli_run("submit", "-", data=invalid, success=False)
        self.assertEqual(self.cli_run("status")["usage"]["active"], 1)
        self.cli_run("submit", "-", data=response)
        state = self.cli_run("submit", "-", data=response)
        self.assertEqual(state["captured"], [1])
        self.assertEqual([j["role"] for j in state["pending"]], ["meta-review"])
        self.assertEqual(state["usage"]["unmetered"], 1)
        self.cli_run("export", "--out", "record.json")
        snap = json.loads((self.work / "record.json").read_text(encoding="utf-8"))
        self.assertNotIn(task["ticket"], encode(snap))
        self.cli_run("export", "--out", "record.json", success=False)
        info = self.cli_run("audit")
        self.assertFalse(info["all_successes_distinct_codex"])
        self.cli_run("report", "--out", "result.md")
        self.cli_run("report", "--brief", "--out", "brief.md")
        self.assertIn("研究简报", (self.work / "brief.md").read_text(encoding="utf-8"))
        self.assertIn("未完成任务", (self.work / "result.md").read_text(encoding="utf-8"))
        self.cli_run("extend", "4")
        self.assertEqual(self.cli_run("status")["limit"], 6)
        self.cli_run("change", "-", data={"goal": "新目标"})
        self.assertEqual(self.cli_run("status")["revision"], 2)
        self.assertFalse(list(self.root.rglob("*.sqlite3")))
        self.assertFalse(list(self.root.rglob("*.pyc")))

    def test_host_can_report_tool_activity_without_exporting_raw_logs(self):
        self.cli_run("init", "--goal", "verify")
        item = self.cli_run("claim", "--worker", "host")["task"]
        answer = Scripted().reply(item["packet"])
        data = dict(ticket=item["ticket"], result=answer,
                    receipt={"tools": {"web_search": 2}, "tool_failures": {"web_search": 1}})
        self.cli_run("submit", "-", data=dict(data, receipt={"tools": {"x": "payload"}}), success=False)
        self.cli_run("submit", "-", data=data)
        info = self.cli_run("audit")
        self.assertEqual(info["tools"], {"web_search": 2})
        self.assertEqual(info["tool_failures"], {"web_search": 1})
        self.assertEqual(info["attempts_with_tool_telemetry"], 1)
        self.assertFalse(info["all_successes_distinct_codex"])

    def test_local_library_keeps_versioned_matches_with_and_without_feedback(self):
        folder = self.work / "参考材料"
        folder.mkdir()
        article = folder / "测量.txt"
        article.write_text("zeroing failed. 复位条件不明", encoding="utf-8")
        (folder / "other.md").write_text("unrelated", encoding="utf-8")
        (folder / ".env").write_text("secret", encoding="utf-8")
        for label, args in (("full", []), ("no-meta", ["--ablate", "meta-review"])):
            self.folder = label
            self.cli_run("init", "--goal", "why", "--library", "参考材料",
                         "--local-query", "复位", *args)
            item = self.cli_run("claim", "--worker", "w")["task"]
            data = item["packet"]["inputs"]["study"]
            self.assertIn("复位条件不明", encode(data))
            self.assertNotIn("unrelated", encode(data))
            self.assertNotIn("secret", encode(data))
            key, = data["sources"]
            entry = data["catalog"][key]
            self.assertEqual(len(entry["sha256"]), 64)
            self.assertEqual(entry["kind"], "file")
            self.assertFalse(entry["external"])
            self.assertIn("测量.txt", entry["locator"])
            article.write_text("changed 复位条件不明", encoding="utf-8")
            self.assertEqual(self.cli_run("export")["calls"][0]["packet"]["inputs"]["study"], data)

    def test_recall_returns_exact_historical_records_outside_the_source_tree(self):
        self.cli_run("init", "--goal", "first question")
        self.cli_run("change", "-", data={"goal": "current question"})
        match = self.cli_run("recall", "--query", "first question")["records"][0]
        self.assertEqual(match["revision"], 1)
        self.assertEqual(self.cli_run("recall", "--record", match["id"])["records"], [match])
        self.assertEqual(self.cli_run("recall", "--revision", "2")["records"][0]["revision"], 2)
        self.cli_run("recall", "--record", "unknown", success=False)

    def test_project_and_profile_stay_with_the_run(self):
        (self.work / "资料 一").mkdir()
        self.cli_run("init", "--goal", "verify", "--project", "资料 一", "--profile", "research")
        config = self.cli_run("export")["state"]["config"]
        self.assertEqual(Path(config["project"]), (self.work / "资料 一").resolve())
        self.assertEqual(config["profile"], "research")
        self.folder = "其他"
        self.cli_run("init", "--goal", "verify", "--project", "absent", success=False)
        self.assertFalse((self.work / self.folder).exists())

    def test_lost_job_and_manual_retry_on_an_independent_copy(self):
        self.cli_run("init", "--goal", "ASCII / 中文")
        job = self.cli_run("claim", "--worker", "host-a")["task"]
        self.cli_run("recover", str(job["job"]))
        self.assertEqual(self.cli_run("status")["status"], "needs_resolution")
        self.cli_run("retry", str(job["job"]), "--reason", "worker stopped")
        new = self.cli_run("claim", "--worker", "host-b")["task"]
        self.assertNotEqual(new["ticket"], job["ticket"])
        self.assertEqual(self.cli_run("audit")["attempts"], {"unknown": 1, "running": 1})

    def test_optional_modules_may_be_absent_but_full_run_will_not_impersonate_them(self):
        entry = self.root / "co-scientist-reflection/SKILL.md"
        entry.rename(entry.with_suffix(".disabled"))
        self.assertIn("missing installed skill", self.cli_run("doctor", success=False))
        self.cli_run("init", "--goal", "test", success=False)
        self.assertFalse((self.work / self.folder).exists())
        self.cli_run("init", "--goal", "test", "--workers", "1", success=False)
        self.assertFalse((self.work / self.folder).exists())

    def test_do_not_silently_change_a_study_midrun(self):
        self.cli_run("init", "--goal", "test")
        entry = self.root / "co-scientist-evolution/SKILL.md"
        entry.write_text(entry.read_text(encoding="utf-8") + "\nchange\n", encoding="utf-8")
        self.assertIn("differ", self.cli_run("claim", "--worker", "w", success=False))
        self.assertEqual(self.cli_run("status")["usage"]["calls"], 0)


    def test_changed_engine_code_blocks_a_new_task_but_not_inspection(self):
        self.cli_run("init", "--goal", "verify")
        source = self.cli.parent / "methods.py"
        source.write_text(source.read_text(encoding="utf-8") + "\n# different code\n", encoding="utf-8")
        self.assertIn("runtime", self.cli_run("claim", "--worker", "w", success=False))
        self.assertEqual(self.cli_run("status")["usage"]["calls"], 0)
        self.assertTrue(self.cli_run("export")["state"]["config"]["engine"])
        self.assertEqual(self.cli_run("audit")["attempts"], {})


    def test_reuse_compatible_windows_execution_without_global_changes(self):
        from unittest.mock import patch
        import runtime
        self.cli_run("init", "--goal", "verify")
        folder = self.work / self.folder
        with patch("shutil.which", return_value="codex.exe"), patch.object(
                runtime.Codex, "check_shell", return_value=dict(default=False, prefer_mxc=True)) as check:
            first = runtime.local_worker(folder, platform="nt")
            self.assertEqual(first.options(), ["-c", "features.prefer_mxc=true"])
            self.assertEqual(runtime.local_worker(folder, platform="nt").options(), first.options())
            check.assert_called_once()
        self.assertEqual(self.cli_run("status")["usage"]["calls"], 0)
        self.assertTrue(self.cli_run("audit")["shell_probe"]["prefer_mxc"])
        self.folder = "另一题"
        self.cli_run("init", "--goal", "verify")
        with patch("shutil.which", return_value="codex.exe"), patch.object(
                runtime.Codex, "check_shell", return_value=dict(default=True, prefer_mxc=None)):
            self.assertEqual(runtime.local_worker(self.work / self.folder, platform="nt").options(), [])

    def test_failed_windows_probe_is_rechecked_after_return_to_a_working_terminal(self):
        from unittest.mock import patch
        import runtime
        self.cli_run("init", "--goal", "resume a study with a local simulator")
        folder = self.work / self.folder
        initial = dict(default=False, prefer_mxc=False)
        available = dict(default=False, prefer_mxc=True)
        with patch("shutil.which", return_value="codex.exe"), patch.object(
                runtime.Codex, "check_shell", side_effect=[initial, available]) as check:
            self.assertEqual(runtime.local_worker(folder, platform="nt").options(), [])
            self.assertEqual(runtime.local_worker(folder, platform="nt").options(),
                             ["-c", "features.prefer_mxc=true"])
            self.assertTrue(runtime.local_worker(folder, platform="nt").prefer_mxc)
            self.assertEqual(check.call_count, 2)
        self.assertEqual(self.cli_run("status")["usage"]["calls"], 0)
        self.assertEqual(self.cli_run("audit")["shell_probe"], available)
        events = self.cli_run("export")["events"]
        self.assertEqual([e["data"] for e in events if e["kind"] == "shell_probe"], [initial, available])

    def test_handoff_preserves_exit_and_labels_same_context_as_self_review(self):
        from ledger import transaction
        from report import report
        import runtime
        self.cli_run("init", "--study", "-", "--calls", "8", data=STUDY)
        folder = self.work / self.folder
        with transaction(folder) as tx:
            task = tx.claim(runtime.load_flow(tx), "codex")
            tx.fail(task["ticket"], "Codex CLI exited 1", unknown=True)
        pending = self.cli_run("status")["pending"]
        self.assertEqual(pending[0]["diagnostic"], "Codex CLI exited 1")
        self.assertIn("Codex CLI exited 1", report(self.cli_run("export"), brief=True))
        self.cli_run("retry", str(task["job"]), "--reason", "process stopped, host takes over")
        for actor in ("first-role", "second-role"):
            item = self.cli_run("claim", "--worker", actor)["task"]
            self.cli_run("submit", "-", data=dict(ticket=item["ticket"], result=Scripted().reply(item["packet"]),
                                                  receipt={"context": "same-private-label"}))
        stats = self.cli_run("audit")
        self.assertEqual(stats["host"], dict(completed=2, distinct_contexts=1, missing_context=0))
        snap = self.cli_run("export")
        for choice in (True, False):
            text = report(snap, brief=choice)
            self.assertIn("自审", text)
            self.assertIn("未确认结果 1", text)
            self.assertNotIn("same-private-label", text)
        with transaction(folder) as tx:
            item = tx.claim(runtime.load_flow(tx), "codex")
            tx.fail(item["ticket"], "Codex CLI exited 1 with user-supplied data", unknown=True)
        self.assertNotIn("user-supplied", encode(self.cli_run("status")))
        self.assertNotIn("user-supplied", report(self.cli_run("export")))
