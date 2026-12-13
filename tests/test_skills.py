import io
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from crux.adapters.fake import FakeAdapter
from crux.cli import main
from crux.comparison import shared_inputs
from crux.files import digest, encode, parse_json, read_json
from crux.methods import NAMES, export, read_skill, versions
from crux.storage import verify
from crux.workflow.runner import resume, start
from tests.test_assessment import spec
from tests.test_contracts import EXAMPLE


def invoke(*args, expected=0):
    stdout, stderr = io.StringIO(), io.StringIO()
    with redirect_stdout(stdout), redirect_stderr(stderr):
        status = main([str(a) for a in args])
    if status != expected:
        raise AssertionError(f"CLI returned {status}: {stdout.getvalue()} {stderr.getvalue()}")
    return stdout.getvalue()


class SkillTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_portable_export_and_scope(self):
        self.assertEqual({m["name"] for m in parse_json(invoke("skills", "list"))}, set(NAMES))
        out = self.root / "portable"
        invoke("skills", "export", out)
        for name in NAMES:
            meta, text = read_skill(name)
            self.assertEqual(text, invoke("skills", "show", name))
            self.assertEqual(digest((out / name / "SKILL.md").read_bytes()), meta["sha256"])
        with self.assertRaises(FileExistsError):
            export(out, ["crux-review"])
        with self.assertRaises(ValueError):
            export(self.root / "never", ["../unsafe"])
        self.assertFalse((self.root / "never").exists())

    def test_same_task_and_contract(self):
        goal = EXAMPLE / "research-goal.md"
        inputs = [goal, "--evidence", EXAMPLE / "evidence.json"]
        command = ["skills", "review", *inputs]
        standalone = parse_json(invoke(*command))
        invoke("assess", *inputs, "--mode", "single", "--skills", "--workspace", self.root)
        path = next(self.root.glob("projects/pilot/runs/*"))
        task = path / "tasks/assess-solo/1"
        self.assertEqual(read_json(task / "request.json"), standalone["request"])
        self.assertEqual(read_json(task / "schema.json"), standalone["schema"])
        self.assertEqual(read_json(task / "task.json")["idempotency_key"], standalone["task_sha256"])
        raw = read_json(task / "response.json")
        result = self.root / "response.json"
        for update, status, verdict in [
            ({}, 0, "eligible"), ({"supporting_evidence": []}, 0, "blocked"),
            ({"supporting_evidence": ["missing"]}, 2, None), ({"target_id": "Q002"}, 2, None),
            ({"nearest_work": ["missing"]}, 2, None),
        ]:
            result.write_bytes(encode({"reviews": [dict(raw["reviews"][0], **update)]}))
            answer = invoke(*command, "--response", result, expected=status)
            if verdict:
                self.assertEqual(parse_json(answer)["outcome"], verdict)
        self.assertEqual(len(list(self.root.glob("projects/pilot/runs/*"))), 1)

    async def test_skill_identity_resume_and_comparison(self):
        setup = spec("ideate")
        setup.skills = versions()
        path, result = await start(self.root, setup, FakeAdapter(), 4)
        self.assertEqual(result["status"], "paused")
        with patch("crux.storage.versions", return_value={}):
            with self.assertRaisesRegex(ValueError, "skill versions"):
                await resume(path, FakeAdapter())
        _, final = await resume(path, FakeAdapter())
        self.assertEqual((final["calls"], final["status"]), (11, "succeeded"))
        self.assertEqual(verify(path), final)
        for job, name in [("generate-1","hypothesize"), ("r0-domain","review"),
                          ("M001","compare"), ("evolve-1-*","revise")]:
            request = read_json(next(path.glob(f"tasks/{job}/1/request.json")))
            text = (path / f"skills/crux-{name}/SKILL.md").read_text(encoding="utf-8")
            self.assertIn(text.split("---\n", 2)[-1].strip(), request["instructions"])
        with self.assertRaisesRegex(ValueError, "identical inputs"):
            shared_inputs(setup, spec("ideate"))
        (path / "skills/crux-review/SKILL.md").write_text("changed")
        with self.assertRaisesRegex(ValueError, "changed artifact"):
            verify(path)
