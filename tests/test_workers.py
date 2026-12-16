"""Strict handoff, provenance and CLI boundary checks, with no model requests."""
import asyncio
import sys
from unittest.mock import patch
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/co-scientist/scripts"))
from codex_worker import Codex, parse_events
from dispatcher import WorkerError
from ledger import encode
from protocol import check_answer, make_packet, manifest, prompt, ROLES, OWNERS


class WorkerTests(unittest.TestCase):
    def test_every_specialist_has_an_operation_and_loads_its_instructions(self):
        self.assertEqual(set(manifest()), {"supervisor", *ROLES})
        for action, role in OWNERS.items():
            packet = make_packet(action, {"study": {}, "choices": ["expand"]})
            text = prompt(packet)
            if role in ROLES:
                self.assertIn(f"name: co-scientist-{role}", text)
            packet["skill_hash"] = "invalid"
            with self.assertRaises(ValueError):
                prompt(packet)
        with tempfile.TemporaryDirectory() as empty:
            with self.assertRaisesRegex(ValueError, "missing installed"):
                manifest(Path(empty))

    def test_action_includes_relevant_installed_reference_and_fixes_its_version(self):
        packet = make_packet("generate", {"study": {}})
        text = prompt(packet)
        self.assertIn("怎样提出有区别的科研假设", text)
        self.assertNotIn("论文写作与修改", text)
        self.assertIn("references/prompts.md", packet["references"])
        packet["references"]["references/prompts.md"] = "later"
        with self.assertRaisesRegex(ValueError, "reference"):
            prompt(packet)

    def test_no_untraceable_source_or_missing_forecast(self):
        packet = make_packet("generate", {"study": {"sources": {"s": "abc"}, "cases": {"q": "x"}}})
        proposal = dict(title="t", claim="c", mechanism="m", prediction="p", test="t", safety="clear",
                        falsifier="f", limitations="l", evidence=[], forecasts=[])
        with self.assertRaisesRegex(ValueError, "forecast"):
            check_answer(packet, proposal)
        proposal["forecasts"] = [dict(case_id="q", value="1")]
        check_answer(packet, proposal)
        proposal["evidence"] = [dict(source="s", quote="invented", support="reason")]
        with self.assertRaisesRegex(ValueError, "untraceable"):
            check_answer(packet, proposal)
        proposal["evidence"][0]["quote"] = "abc"
        check_answer(packet, proposal)
        with self.assertRaisesRegex(ValueError, "wrong fields"):
            check_answer(packet, dict(proposal, next_action="run shell"))

    def test_tool_activity_is_counted_without_copying_commands_arguments_or_results(self):
        events = [dict(type="thread.started", thread_id="private"),
                  dict(type="turn.started")]
        for kind in ("command_execution", "web_search", "mcp_tool_call", "collab_tool_call",
                     "file_change", "dynamic_tool_call", "something_new"):
            events.append(dict(type="item.completed", item=dict(
                type=kind, command="private", result="private", status="completed")))
        events += [dict(type="item.completed", item=dict(type="agent_message", text='{"ok":true}')),
                   dict(type="turn.completed", usage={"output_tokens": 10})]
        answer, receipt = parse_events("\n".join(map(encode, events)).encode())
        self.assertTrue(answer["ok"])
        self.assertEqual(receipt["tools"]["command_execution"], 1)
        self.assertEqual(receipt["tools"]["collab_tool_call"], 1)
        self.assertEqual(receipt["tools"]["mcp_tool_call"], 1)
        self.assertEqual(receipt["tools"]["web_search"], 1)
        self.assertNotIn("private", encode(receipt))
        self.assertNotIn("tokens", receipt)

    def test_worker_uses_the_host_project_and_existing_configuration(self):
        events = [dict(type="thread.started", thread_id="session"),
                  dict(type="turn.started"),
                  dict(type="item.completed", item=dict(type="agent_message", text='{"ok":true}')),
                  dict(type="turn.completed", usage={})]
        with tempfile.TemporaryDirectory(prefix="课题 with spaces ") as project:
            class Process:
                returncode = 0

                async def communicate(self, body):
                    self.sent = body.decode()
                    return "\n".join(map(encode, events)).encode(), b""

            proc = Process()
            with patch("shutil.which", return_value="codex.exe"), patch(
                    "asyncio.create_subprocess_exec", return_value=proc) as spawn:
                worker = Codex(project=project)
                result, receipt = asyncio.run(worker.complete(make_packet("plan", {"study": {}})))
            self.assertTrue(result["ok"])
            args, kw = spawn.call_args
            self.assertEqual(Path(kw["cwd"]).resolve(), Path(project).resolve())
            self.assertTrue({"--json", "--output-schema", "-"} <= set(args))
            self.assertFalse(set(args) & {"--disable", "--ignore-user-config", "--ignore-rules",
                                          "--sandbox", "--dangerously-bypass-approvals-and-sandbox", "-c"})
            self.assertNotRegex(proc.sent, "不再分派|不调用工具|不联网|不嵌套调度|不读取文件")
            self.assertIn("Web Search", proc.sent)

    def test_model_receipts_and_failures_are_not_inferred_from_tool_text(self):
        events = [dict(type="thread.started", thread_id="ctx"),
                  dict(type="item.completed", item=dict(type="agent_message", text='{"choice":"ok"}')),
                  dict(type="turn.completed", usage=dict(input_tokens=40, cached_input_tokens=30,
                                                         output_tokens=6))]
        def parse():
            return parse_events("\n".join(map(encode, events)).encode())
        body, info = parse()
        self.assertEqual(body["choice"], "ok")
        self.assertEqual(info["tokens"], 46)
        events[-1]["usage"].clear()
        self.assertNotIn("tokens", parse()[1])
        events.insert(1, dict(type="item.completed", item=dict(type="error", message="preflight")))
        events.insert(2, dict(type="turn.started"))
        self.assertEqual(parse()[1]["startup_warnings"], 1)
        events[1], events[2] = events[2], events[1]
        with self.assertRaises(WorkerError):
            parse()
        del events[1:3]
        events[1]["item"]["type"] = "command_execution"
        with self.assertRaises(WorkerError):
            parse()


    def test_mxc_diagnostic_is_opt_in_checks_the_same_profile_without_a_model_call(self):
        import subprocess
        with patch("shutil.which", return_value="codex.exe"), patch(
                "subprocess.run", side_effect=[subprocess.CompletedProcess([], 1, b"", b"private"),
                                               subprocess.CompletedProcess([], 0, b"CRUX_OK\r\n", b"")]) as run:
            check = Codex(profile="work").check_shell(platform="nt")
            self.assertFalse(check["default"])
            self.assertTrue(check["prefer_mxc"])
            self.assertNotIn("private", repr(check))
            for call in run.call_args_list:
                args = call.args[0]
                self.assertIn("sandbox", args)
                self.assertIn(":read-only", args)
                self.assertIn("--include-managed-config", args)
                self.assertIn("work", args)
                self.assertNotIn("exec", args)
            self.assertIn("features.prefer_mxc=true", run.call_args.args[0])

    def test_per_study_windows_sandbox_choice_keeps_host_approvals_and_tool_flags(self):
        with patch("shutil.which", return_value="codex.exe"):
            args = Codex(prefer_mxc=True).options()
        self.assertEqual(args, ["-c", "features.prefer_mxc=true"])


    def test_cli_search_events_with_two_transport_ids_do_not_drop_the_answer(self):
        start = b'{"type":"thread.started","thread_id":"one"}\n{"type":"turn.started"}\n'
        body = (b'{"type":"item.started","item":{"id":"item_1","type":"web_search","id":"ws_1"}}\n'
                b'{"type":"item.completed","item":{"id":"item_1","type":"web_search","id":"ws_1",'
                b'"action":{"type":"search","query":"private"}}}\n')
        end = (b'{"type":"item.completed","item":{"type":"agent_message","text":"{\\"ok\\":true}"}}\n'
               b'{"type":"turn.completed","usage":{"input_tokens":10,"output_tokens":5}}\n')
        result, receipt = parse_events(start + body + end)
        self.assertTrue(result["ok"])
        self.assertEqual(receipt["tools"], {"web_search": 1})
        self.assertEqual(receipt["tokens"], 15)
        self.assertNotIn("private", encode(receipt))
        for bad in [body.replace(b"web_search", b"agent_message"),
                    body.replace(b'"id":"ws_1"', b'"type":"web_search"'),
                    b'{"type":"item.completed","item":{"type":"web_search","action":'
                    b'{"id":"one","type":"web_search","id":"two"}}}\n']:
            with self.assertRaises(WorkerError):
                parse_events(start + bad + end)
        with self.assertRaises(WorkerError):
            parse_events(start + body + end.replace(b'{\\"ok\\":true}', b'{\\"id\\":1,\\"id\\":2}'))

    def test_only_successful_commands_count_as_observed_calculations(self):
        events = [dict(type="thread.started", thread_id="private"), dict(type="turn.started"),
                  dict(type="item.completed", item=dict(type="command_execution", exit_code=1)),
                  dict(type="item.completed", item=dict(type="agent_message", text='{"ok":true}')),
                  dict(type="turn.completed", usage={})]
        _, receipt = parse_events("\n".join(map(encode, events)).encode())
        self.assertEqual(receipt["tool_failures"], {"command_execution": 1})

    def test_error_is_terminal_but_does_not_discard_tool_counts_or_later_usage(self):
        events = [dict(type="thread.started", thread_id="private thread"), dict(type="turn.started"),
                  dict(type="item.completed", item=dict(type="web_search", result="private article")),
                  dict(type="item.completed", item=dict(type="error", message="private warning")),
                  dict(type="item.completed", item=dict(type="agent_message", text='{"ok":true}')),
                  dict(type="turn.completed", usage=dict(input_tokens=31, output_tokens=7))]
        with self.assertRaisesRegex(WorkerError, "Codex task error") as failure:
            parse_events("\n".join(map(encode, events)).encode())
        error = failure.exception
        self.assertTrue(error.unknown)
        self.assertIsNotNone(error.receipt)
        self.assertEqual(error.receipt["tokens"], 38)
        self.assertEqual(error.receipt["tools"], {"web_search": 1})
        self.assertTrue(error.receipt["partial"])
        self.assertNotIn("private", encode(error.receipt))

    def test_malformed_or_truncated_output_keeps_only_observed_events(self):
        start = [dict(type="thread.started", thread_id="private"), dict(type="turn.started"),
                 dict(type="item.completed", item=dict(type="command_execution", exit_code=2,
                                                       command="private", message="private"))]
        raw = "\n".join(map(encode, start)).encode() + b"\n"
        for tail in (b"", b'{"broken":"private', b'{"type":"item.completed","item":null}',
                     b'{"type":"turn.failed","error":{"message":"private"}}'):
            with self.subTest(tail=tail), self.assertRaises(WorkerError) as failure:
                parse_events(raw + tail)
            error = failure.exception
            self.assertTrue(error.unknown)
            self.assertNotIn("tokens", error.receipt)
            self.assertTrue(error.receipt["partial"])
            self.assertEqual(error.receipt["tool_failures"], {"command_execution": 1})
            self.assertNotIn("private", str(error) + encode(error.receipt))

    def test_cli_exit_failure_keeps_reported_usage_but_never_accepts_a_result(self):
        class Process:
            returncode = 9

            async def communicate(self, body):
                events = [dict(type="thread.started", thread_id="private"), dict(type="turn.started"),
                          dict(type="item.completed", item=dict(type="agent_message", text='{"ok":true}')),
                          dict(type="turn.completed", usage=dict(input_tokens=6, output_tokens=2))]
                return "\n".join(map(encode, events)).encode(), b"private stderr"

        with patch("shutil.which", return_value="codex.exe"), patch(
                "asyncio.create_subprocess_exec", return_value=Process()):
            with self.assertRaisesRegex(WorkerError, "Codex CLI exited 9") as failure:
                asyncio.run(Codex("requested").complete(make_packet("plan", {"study": {}})))
        self.assertTrue(failure.exception.unknown)
        receipt = failure.exception.receipt
        self.assertEqual(receipt["requested_model"], "requested")
        self.assertEqual(receipt["tokens"], 8)
        self.assertTrue(receipt["partial"])
        self.assertNotIn("private", encode(receipt))
