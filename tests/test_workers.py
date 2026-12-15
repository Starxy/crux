"""Strict handoff, provenance and CLI boundary checks, with no model requests."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/co-scientist/scripts"))
from codex_worker import parse_events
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

    def test_no_untraceable_source_or_missing_forecast(self):
        packet = make_packet("generate", {"study": {"sources": {"s": "abc"}, "cases": {"q": "x"}}})
        proposal = dict(title="t", claim="c", mechanism="m", prediction="p", test="t",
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

    def test_model_receipts_not_inferred_and_tools_rejected(self):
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
