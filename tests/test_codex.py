"""Exercise the process boundary without requiring credentials or network."""

import asyncio
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from crux.adapters.base import Request, Response
from crux.adapters.codex import CodexAdapter, environment, invoke_process, parse_events
from crux.files import encode, read_json


class EventTests(unittest.TestCase):
    def test_error_even_with_valid_body_and_zero_exit(self):
        for line in (
            b'{"type":"turn.failed"}', b'{"type":"error"}', b'partial',
            b'{"type":"item.completed","item":{"type":"command_execution"}}',
        ):
            with self.subTest(line=line):
                response = Response(b"{}", stdout=line + b'\n{"type":"turn.completed"}')
                parse_events(response)
                self.assertIsNotNone(response.error)
        response = Response(b"{}", stdout=b'{"type":"thread.started"}')
        parse_events(response)
        self.assertIn("turn.completed", response.error)
        response = Response(stdout=b'{"type":"turn.completed"}')
        parse_events(response)
        self.assertIn("missing final", response.error)

    def test_environment_is_an_allowlist(self):
        with patch.dict(os.environ, {"TEST_SECRET": "unrelated", "OPENAI_API_KEY": "test"}):
            env = environment()
            self.assertNotIn("TEST_SECRET", env)
            self.assertNotIn("OPENAI_API_KEY", env)
            self.assertIn("PATH", {k.upper() for k in env})


class ProcessTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    async def test_real_subprocess_and_event_accounting(self):
        program = (
            "import sys, pathlib\n"
            "pathlib.Path('last.json').write_bytes(sys.stdin.buffer.read())\n"
            "print('{\"type\":\"thread.started\",\"thread_id\":\"test\"}')\n"
            "print('{\"type\":\"turn.completed\",\"usage\":{\"input_tokens\":3}}')\n"
            "print('diagnostic',file=sys.stderr)\n"
        )
        body = encode({"message": "中文"})
        result = await invoke_process([sys.executable, "-c", program], self.root, body, self.root)
        self.assertFalse(result.error)
        self.assertEqual(result.body, body)
        self.assertIn(b"diagnostic", result.stderr)
        self.assertEqual(result.usage, {"input_tokens": 3})
        self.assertEqual(result.session_id, "test")
        timing = read_json(self.root / "timings.json")
        self.assertLessEqual(timing["spawn_seconds"], timing["first_stdout_seconds"])
        self.assertLessEqual(timing["first_stdout_seconds"], timing["process_end_seconds"])
        self.assertNotIn("interrupted_seconds", timing)

    async def test_timeout_reaps_child_and_keeps_diagnostics(self):
        program = (
            "import time,subprocess,sys\n"
            "subprocess.Popen([sys.executable,'-c','import time;time.sleep(20)'])\n"
            "print('started', flush=True)\n"
            "time.sleep(20)\n"
        )
        with self.assertRaises(TimeoutError):
            async with asyncio.timeout(1):
                await invoke_process([sys.executable, "-c", program], self.root, b"", self.root)
        self.assertIn(b"started", (self.root / "partial.stdout").read_bytes())
        timing = read_json(self.root / "timings.json")
        self.assertLessEqual(timing["first_stdout_seconds"], timing["interrupted_seconds"])
        self.assertLessEqual(timing["interrupted_seconds"], timing["process_end_seconds"])

    async def test_log_limit(self):
        with patch("crux.adapters.codex.MAX_LOG", 128):
            result = await asyncio.wait_for(invoke_process(
                [sys.executable, "-c", "print('x'*500000)"], self.root, b"", self.root,
            ), timeout=5)
        self.assertIn("log limit", result.error)

    async def test_command_uses_stdin_no_shell_and_disposable_git_root(self):
        request = Request(id="T1", kind="review", role="domain", instructions="审查",
                          data={"question": "UNTRUSTED"})
        (self.root / "schema.json").write_bytes(b"{}")

        async def mock_process(command, directory, data, workdir):
            self.assertNotIn("UNTRUSTED", " ".join(command))
            self.assertIn(b"UNTRUSTED", data)
            self.assertIn("read-only", command)
            self.assertIn("--ephemeral", command)
            self.assertIn("--output-schema", command)
            self.assertNotEqual(self.root, directory)
            self.assertTrue((directory / "schema.json").is_file())
            return Response()

        with (patch("crux.adapters.codex.shutil.which", return_value="test.exe"),
              patch.object(CodexAdapter, "_local", return_value="test"),
              patch("crux.adapters.codex.invoke_process", side_effect=mock_process) as mock):
            await CodexAdapter().invoke(request, workdir=self.root)
        self.assertFalse(mock.call_args.args[1].exists())
