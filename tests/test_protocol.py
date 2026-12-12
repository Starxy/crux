import tempfile
import unittest
from pathlib import Path

from crux.adapters.fake import FakeAdapter
from crux.files import encode, read_json
from crux.protocol import freeze, verify_plan
from crux.workflow.runner import start
from tests.test_assessment import spec


class ProtocolTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.run, _ = await start(root, spec(
            "ideate", generation={"workers": 1, "ideas_per_worker": 1}, evolution={"max_rounds": 0},
        ), FakeAdapter())
        self.input = root / "inputs"
        self.input.mkdir()
        self.plan = self.input / "plan.json"
        self.lock = root / "locked.json"
        self.plan.write_bytes(encode({
            "id": "P1", "hypothesis_id": "H001", "baseline_commit": "a" * 40,
            "dataset": "data.csv", "data_license": "synthetic test",
            "splits": "split.json", "evaluator": "evaluator.py", "seeds": [1, 2],
            "budget": {"seconds_per_trial": 20, "trials_per_method": 2},
            "primary_metric": "MAE", "acceptance_criteria": ["MAE decreases by 0.1"],
            "controls": ["mean"], "ablations": ["remove feature"],
            "final_test_policy": "single independent evaluation",
        }))
        (self.input / "evaluator.py").write_text("raise RuntimeError('must not run')", encoding="utf-8")
        (self.input / "data.csv").write_bytes(b"id,y\na,1\nb,2\nc,3\n")
        (self.input / "split.json").write_bytes(encode({
            "train": ["a"], "validation": ["b"], "test": ["c"],
        }))

    async def test_freeze_no_execution_overwrite_or_silent_changes(self):
        expected = freeze(self.run, self.plan, self.lock)
        verify_plan(self.run, self.plan, self.lock, expected)
        self.assertEqual(read_json(self.lock)["status"], "pending_human_approval")
        self.assertEqual(read_json(self.lock)["backend"], "fake")
        with self.assertRaises(FileExistsError):
            freeze(self.run, self.plan, self.lock)
        for file in [self.input / name for name in ("data.csv", "evaluator.py", "split.json")]:
            original = file.read_bytes()
            file.write_bytes(original + b" ")
            with self.assertRaisesRegex(ValueError, "changed"):
                verify_plan(self.run, self.plan, self.lock, expected)
            file.write_bytes(original)
        self.plan.write_bytes(encode(dict(read_json(self.plan), seeds=[12, 13])))
        with self.assertRaisesRegex(ValueError, "changed"):
            verify_plan(self.run, self.plan, self.lock, expected)
        self.lock.write_bytes(b"{}")
        with self.assertRaisesRegex(ValueError, "SHA256"):
            verify_plan(self.run, self.plan, self.lock, expected)

    async def test_overlap_and_unsafe_sources(self):
        plan = read_json(self.plan)
        for change in (
            {"dataset": "../outside"}, {"seeds": [0, 0]}, {"seeds": [0, 1, 2]},
            {"hypothesis_id": "H100"}, {"baseline_commit": "HEAD"},
        ):
            self.plan.write_bytes(encode(plan | change))
            with self.subTest(change=change), self.assertRaises(ValueError):
                freeze(self.run, self.plan, self.lock)
        self.plan.write_bytes(encode(plan))
        (self.input / "split.json").write_bytes(encode({
            "train": ["a"], "validation": ["b"], "test": ["b"],
        }))
        with self.assertRaisesRegex(ValueError, "overlapping"):
            freeze(self.run, self.plan, self.lock)
