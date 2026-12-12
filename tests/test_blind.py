"""Check the blinded workflow using synthetic labels, never expert judgments."""

import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from crux.adapters.fake import FakeAdapter
from crux.blind import export_blind, score_blind
from crux.cli import main
from crux.files import digest, encode, parse_json, read_json
from crux.storage import verify
from crux.workflow.runner import start
from tests.test_assessment import spec


class Synthetic(FakeAdapter):
    async def invoke(self, request, *, workdir):
        response = await super().invoke(request, workdir=workdir)
        if request.kind == "baseline":
            data = parse_json(response.body.decode())
            for index, idea in enumerate(data["proposals"], 1):
                group = "alpha beta gamma" if index <= 2 else "delta epsilon theta"
                idea["statement"] = f"优先级 {index}。{group}"
                idea["mechanism"] = f"机制 {index}"
                idea["testable_predictions"] = ["observed change"]
                idea["falsification_conditions"] = ["unchanged <script>"]
            response.body = encode(data)
        return response


class BlindTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.directory = self.root / "packet"
        self.public = self.directory / "review"
        self.labels = self.public / "labels.json"
        self.materials = self.public / "materials.md"

    async def test_mixed_sources_are_hidden_and_children_are_excluded(self):
        solo, _ = await start(self.root, spec("baseline"), FakeAdapter())
        team, original = await start(self.root, spec("ideate"), FakeAdapter())
        self.assertEqual(len(original["hypotheses"]), 5)
        runs = [solo, team]
        sha = export_blind(runs, self.directory)
        self.assertEqual({p.name for p in self.public.iterdir()}, {"materials.md", "labels.json"})
        self.assertEqual(sha, digest((self.directory / "key.json").read_bytes()))
        public = self.materials.read_text("utf-8") + self.labels.read_text("utf-8")
        for marker in [solo.name, team.name, "H001", "H005", "generate-", "solo", "视角", "elo",
                       "eligible", "multi", "ranking", "baseline", "支持证据", "hints"]:
            self.assertNotIn(marker, public)
        self.assertIn("离线模拟", public)
        report = score_blind(runs, self.directory, expected=sha)
        self.assertEqual(len(report["mapping"]), 8)
        self.assertEqual(len(report["pairs"]), 28)
        self.assertEqual(report["within_runs"]["missing"], 12)
        self.assertEqual(report["between_runs"]["missing"], 16)
        self.assertEqual(sum(p["hint"] is None for p in report["pairs"]), 16)
        self.assertTrue(all(r["pairs"] == 6 for r in report["by_run"].values()))
        self.assertIsNone(report["within_runs"]["false_positive_rate"])
        self.assertIsNone(report["within_runs"]["false_negative_rate"])
        self.assertEqual(verify(team), original)
        with self.assertRaisesRegex(ValueError, "source runs changed"):
            score_blind(runs[::-1], self.directory)

    async def test_rates_use_only_definite_labels_and_cover_all_possible_pairs(self):
        solo, original = await start(self.root, spec("ideate", agent_mode="single"), Synthetic())
        sha = export_blind([solo], self.directory)
        text = self.materials.read_text("utf-8")
        self.assertNotIn("优先级", text)
        self.assertIn("alpha beta gamma", text)
        self.assertIn("observed change", text)
        self.assertIn("unchanged &lt;script&gt;", text)
        self.assertIn("优先级 1", original["hypotheses"][0]["statement"])
        key = read_json(self.directory / "key.json")
        synthetic = {
            ("H001", "H002"): "duplicate",  # true positive
            ("H003", "H004"): "distinct",   # false positive
            ("H001", "H003"): "duplicate",  # false negative
            ("H001", "H004"): "distinct",   # true negative
            ("H002", "H003"): "unsure",
        }
        data = read_json(self.labels)
        rows = []
        for pair in data["pairs"]:
            ids = tuple(sorted(key["mapping"][pair[k]]["hypothesis_id"] for k in ("a", "b")))
            if ids in synthetic:
                rows.append({**pair, "label": synthetic[ids], "reason": "synthetic test"})
        returned = self.root / "returned.json"
        returned.write_bytes(encode({**data, "reviewer": "fixture", "pairs": rows[::-1]}))
        report = score_blind([solo], self.directory, returned, sha)
        self.assertEqual(report["labels_sha256"], digest(returned.read_bytes()))
        self.assertEqual(report["within_runs"], {
            "pairs": 6, "missing": 1, "unsure": 1, "duplicate": 2, "distinct": 2, "hints": 2,
            "true_positive": 1, "false_positive": 1, "true_negative": 1, "false_negative": 1,
            "false_positive_rate": 0.5, "false_negative_rate": 0.5,
        })
        self.assertEqual(score_blind([solo], self.directory)["within_runs"]["missing"], 6)
        self.assertEqual(verify(solo), original)

    async def test_reject_wrong_packet_invalid_or_ambiguous_labels(self):
        run, _ = await start(self.root, spec("baseline"), Synthetic())
        export_blind([run], self.directory)
        other = self.root / "other"
        export_blind([run], other)
        with self.assertRaisesRegex(ValueError, "different packet"):
            score_blind([run], self.directory, other / "review/labels.json")
        data = read_json(self.labels)
        row = data["pairs"][0]
        for rows in ([row, row], [dict(row, a=row["b"], b=row["a"])], [dict(row, b=row["a"])],
                     [dict(row, b="C999")], [dict(row, label="yes")], [dict(row, verdict=True)]):
            with self.subTest(rows=rows):
                self.labels.write_bytes(encode({**data, "reviewer": "R1", "pairs": rows}))
                with self.assertRaises(ValueError):
                    score_blind([run], self.directory)
        self.labels.write_bytes(encode({**data, "pairs": [dict(row, label="unsure")]}))
        with self.assertRaisesRegex(ValueError, "reviewer"):
            score_blind([run], self.directory)

    async def test_reject_tampering_and_never_overwrite_source_or_packet(self):
        run, _ = await start(self.root, spec("baseline"), Synthetic())
        with self.assertRaisesRegex(ValueError, "outside"):
            export_blind([run], run / "unexpected")
        self.assertFalse((run / "unexpected").exists())
        sha = export_blind([run], self.directory)
        with self.assertRaises(FileExistsError):
            export_blind([run], self.directory)
        with self.assertRaisesRegex(ValueError, "SHA256"):
            score_blind([run], self.directory, expected="0" * 64)
        key = self.directory / "key.json"
        original = key.read_bytes()
        modified = read_json(key)
        modified["sources"][0]["hints"] = []
        key.write_bytes(encode(modified))
        with self.assertRaisesRegex(ValueError, "review key"):
            score_blind([run], self.directory)
        key.write_bytes(original)
        self.materials.write_text("edited", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "materials changed"):
            score_blind([run], self.directory, expected=sha)
        (run / "hypotheses/H001.json").write_bytes(b"{}")
        with self.assertRaisesRegex(ValueError, "changed artifact"):
            score_blind([run], self.directory)

    async def test_invalid_sources_and_too_small_pools_fail_before_export(self):
        solo, _ = await start(self.root, spec("baseline"), FakeAdapter())
        other = spec("baseline")
        other.inputs.question.statement = "different"
        changed, _ = await start(self.root, other, FakeAdapter())
        one = spec("baseline", generation={"workers": 1, "ideas_per_worker": 1})
        small, _ = await start(self.root, one, FakeAdapter())
        paused, _ = await start(self.root, spec("ideate"), FakeAdapter(), pause_after=1)
        assessment, _ = await start(self.root, spec(agent_mode="single"), FakeAdapter())
        for runs in ([solo, solo], [solo, changed], [small], [paused], [assessment]):
            with self.subTest(runs=runs), self.assertRaises(ValueError):
                export_blind(runs, self.directory)
            self.assertFalse(self.directory.exists())

    async def test_possible_route_in_free_text_stops_export(self):
        class Disclosed(Synthetic):
            async def invoke(self, request, *, workdir):
                result = await super().invoke(request, workdir=workdir)
                result.body = result.body.replace(b"observed change", b"source H002, rank 3")
                return result

        run, _ = await start(self.root, spec("baseline"), Disclosed())
        with self.assertRaisesRegex(ValueError, "rank"):
            export_blind([run], self.directory)
        self.assertFalse(self.directory.exists())

    async def test_public_commands_are_offline(self):
        run, _ = await start(self.root, spec("baseline"), Synthetic())
        args = [str(run), str(self.directory)]
        with patch("crux.cli.CodexAdapter", side_effect=AssertionError):
            with redirect_stdout(io.StringIO()) as first:
                self.assertEqual(main(["blind", *args]), 0)
            with redirect_stdout(io.StringIO()) as second:
                self.assertEqual(main(["score-blind", *args, "--sha256", first.getvalue().strip()]), 0)
        self.assertEqual(parse_json(second.getvalue())["within_runs"]["missing"], 6)
