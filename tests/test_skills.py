import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from crux.adapters.fake import FakeAdapter
from crux.files import read_json
from crux.methods import NAMES, ROUTES, read_skill
from crux.storage import verify
from crux.workflow.runner import resume, start
from tests.support import small


class SkillTests(unittest.IsolatedAsyncioTestCase):
    async def test_only_current_research_methods_are_snapshot_and_applied(self):
        self.assertEqual(set(NAMES), {"crux-" + name for name in (
            "plan", "hypothesize", "review", "revise", "compare", "debate", "meta-review",
            "overview", "proximity", "literature", "evidence")})
        with tempfile.TemporaryDirectory() as temp:
            path, result = await start(Path(temp), small(), FakeAdapter(), 4)
            self.assertEqual(result["status"], "paused")
            with patch("crux.storage.versions", return_value={}):
                with self.assertRaisesRegex(ValueError, "skill versions"):
                    await resume(path, FakeAdapter())
            _, final = await resume(path, FakeAdapter())
            self.assertEqual(verify(path), final)
            for file in path.glob("tasks/*/1/request.json"):
                request = read_json(file)
                name = "crux-" + ROUTES[request["kind"]]
                text = (path / f"skills/{name}/SKILL.md").read_text(encoding="utf-8")
                self.assertEqual(text, read_skill(name)[1])
                self.assertIn(text.split("---\n", 2)[-1].strip(), request["instructions"])
            (path / "skills/crux-review/SKILL.md").write_text("changed")
            with self.assertRaisesRegex(ValueError, "changed artifact"):
                verify(path)
