"""Exercise the ranking skill exactly as an agent in another project would."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPT = (Path(__file__).resolve().parents[1] / ".agents" / "skills"
          / "co-scientist-ranking" / "scripts" / "elo.py")


def match(mid="M1", pair=("H1", "H2"), ab="A", ba="B"):
    return {"id": mid, "pair": list(pair), "ab": ab, "ba": ba,
            "judge": "同一会话换序", "reason": "计分用例，非真实评审"}


def tournament(*matches, count=2):
    return {"question": "先检验哪项假设？", "criterion": "区分竞争机制的能力",
            "candidates": {f"H{i}": f"方案 {i}" for i in range(1, count + 1)},
            "matches": list(matches)}


class EloTest(unittest.TestCase):
    def run_cli(self, data, *, invalid=False):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "研究 01.json"
            raw = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False)
            path.write_bytes(raw.encode("utf-8"))
            result = subprocess.run([sys.executable, "-I", str(SCRIPT), str(path)],
                                    cwd=work, capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(path.read_bytes(), raw.encode("utf-8"))
            self.assertEqual(list(Path(work).iterdir()), [path])
        if invalid:
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stdout, "")
            self.assertNotIn("Traceback", result.stderr)
            return result.stderr
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_reversed_vote_names_the_same_winner_once(self):
        result = self.run_cli(tournament(match()))
        self.assertEqual(result["matches"][0]["winner"], "H1")
        rows = result["groups"][0]
        self.assertEqual([(r["id"], r["elo"], r["games"]) for r in rows],
                         [("H1", 1212, 1), ("H2", 1188, 1)])

    def test_disagreement_and_abstention_are_not_draws(self):
        book = tournament(match(ab="A", ba="A"),
                          match("M2", ab="tie", ba="B"),
                          match("M3", ab="abstain", ba="B"),
                          match("M4", ab="B", ba="A"))
        result = self.run_cli(book)
        self.assertEqual([m["status"] for m in result["matches"]],
                         ["disputed", "disputed", "abstain", "win"])
        self.assertEqual([m["winner"] for m in result["matches"]], [None, None, None, "H2"])
        self.assertEqual(result["groups"][0][0]["elo"], 1212)
        self.assertEqual(result["groups"][0][0]["games"], 1)

    def test_agreed_draw_uses_half_a_point_against_the_current_rating(self):
        result = self.run_cli(tournament(match(), match("M2", ("H3", "H1"), "tie", "tie"),
                                         count=3))
        self.assertEqual(result["matches"][1]["status"], "draw")
        self.assertIsNone(result["matches"][1]["winner"])
        self.assertEqual([(r["id"], r["elo"]) for r in result["groups"][0]],
                         [("H1", 1211.59), ("H3", 1200.41), ("H2", 1188)])

    def test_only_scored_pairs_connect_groups_and_count_toward_coverage(self):
        result = self.run_cli(tournament(
            match(), match("M2", ("H4", "H3"), "tie", "tie"),
            match("M3", ("H2", "H3"), "B", "B"),
            match("M4", ("H5", "H4"), "A", "abstain"), count=6))
        self.assertEqual([[r["id"] for r in group] for group in result["groups"]],
                         [["H1", "H2"], ["H3", "H4"]])
        self.assertEqual(result["unrated"], ["H5", "H6"])
        self.assertEqual(result["coverage"], {"scored_pairs": 2, "possible_pairs": 15})

    def test_reusing_an_id_or_rescoring_a_settled_pair_fails_closed(self):
        errors = [
            (match(pair=("H2", "H3")), "id"),
            (match("M2", ("H2", "H1")), "pair"),
            (match("M2", ("H1", "H2"), "tie", "tie"), "pair"),
        ]
        for repeated, field in errors:
            with self.subTest(match=repeated):
                message = self.run_cli(tournament(match(), repeated, count=3), invalid=True)
                self.assertIn(field, message)

    def test_match_requires_two_known_different_versions_and_valid_position_votes(self):
        invalid_fields = [
            ("pair", ["H1", "H1"]), ("pair", ["H1", "H4"]),
            ("pair", "H1"), ("pair", ["H2"]), ("pair", [[], "H1"]),
            ("ab", "H1"), ("ba", ""), ("ab", False), ("ba", ["B"]),
            ("ba", "typo"), ("id", " "), ("judge", None), ("reason", "  "),
        ]
        for field, value in invalid_fields:
            with self.subTest(field=field, value=value):
                row = match()
                row[field] = value
                self.assertIn(field, self.run_cli(tournament(row), invalid=True))

    def test_incomplete_or_ambiguous_books_produce_diagnostics_without_standings(self):
        for book in [[], {}, tournament(1), tournament({}), tournament({**match(), "winner": "H2"}),
                     {**tournament(), "matches": {}}, {**tournament(), "question": None},
                     {**tournament(), "criterion": ""}, {**tournament(), "candidates": []},
                     {**tournament(), "candidates": {"": "no id"}},
                     {**tournament(), "candidates": {"H1": " "}},
                     {**tournament(), "candidates": {" H1": "bad id"}},
                     {**tournament(), "scores": {"H1": 2300}}]:
            with self.subTest(book=book):
                self.assertIn("error:", self.run_cli(book, invalid=True))

    def test_duplicate_json_keys_cannot_silently_overwrite_a_vote_or_a_candidate(self):
        text = json.dumps(tournament(match()))
        for old, duplicate in [('"ab":', '"ab": "B", "ab":'),
                               ('"H1":', '"H1": "another", "H1":')]:
            with self.subTest(key=old):
                message = self.run_cli(text.replace(old, duplicate), invalid=True)
                self.assertIn("duplicate", message)

    def test_score_report_identifies_the_question_and_first_side_change(self):
        book = tournament(match(ab="B", ba="A"), match("M2", ("H1", "H3"), "A", "A"),
                          count=3)
        result = self.run_cli(book)
        self.assertEqual(result["question"], book["question"])
        self.assertEqual(result["criterion"], book["criterion"])
        self.assertEqual([m["delta_first"] for m in result["matches"]], [-12, 0])

    def test_order_matrix_has_only_two_decisive_votes_and_one_agreed_tie(self):
        votes = ("A", "B", "tie", "abstain")
        records = []
        for ab in votes:
            for ba in votes:
                index = len(records) + 1
                pair = (f"H{2 * index - 1}", f"H{2 * index}")
                records.append(match(f"M{index}", pair, ab, ba))
        report = self.run_cli(tournament(*records, count=32))
        expected = [
            ["disputed", "win", "disputed", "abstain"],
            ["win", "disputed", "disputed", "abstain"],
            ["disputed", "disputed", "draw", "abstain"],
            ["abstain", "abstain", "abstain", "abstain"],
        ]
        self.assertEqual([m["status"] for m in report["matches"]],
                         [item for row in expected for item in row])
        self.assertEqual(report["coverage"]["scored_pairs"], 3)
        self.assertEqual(len(report["unrated"]), 26)

    def test_no_valid_comparison_means_no_leader(self):
        for book in [tournament(count=1), tournament(match(ab="abstain")),
                     tournament(match(ab="A", ba="A"))]:
            with self.subTest(book=book):
                result = self.run_cli(book)
                self.assertEqual(result["groups"], [])
                self.assertEqual(result["unrated"], sorted(book["candidates"]))
