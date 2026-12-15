"""Test the portable command without importing its implementation."""

import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = (Path(__file__).resolve().parents[1] / ".agents" / "skills"
          / "co-scientist-proximity" / "scripts" / "proximity.py")


def study():
    return {"goal": "分辨当次响应和滞后",
            "candidates": {
                "H1": {"mechanism": "保留前值", "prediction": "首点为 6"},
                "H2": {"mechanism": "保留前值", "prediction": "首点为 9"},
                "H3": {"test": "重测"},
            }}


class ProximityTest(unittest.TestCase):
    def graph(self, data, invalid=False):
        with tempfile.TemporaryDirectory() as temp:
            filename = Path(temp) / "近邻 01.json"
            raw = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False)
            filename.write_bytes(raw.encode())
            result = subprocess.run(
                [sys.executable, "-I", "-S", str(SCRIPT), str(filename)],
                cwd=temp, capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(filename.read_bytes(), raw.encode())
            self.assertEqual(list(Path(temp).iterdir()), [filename])
        if invalid:
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stdout, "")
            self.assertNotIn("Traceback", result.stderr)
            self.assertIn("error:", result.stderr)
            return
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_smoothed_idf_and_normalization_use_only_documents_with_the_field(self):
        # In the mechanism corpus only "ab" is shared. The longer document
        # also contributes two equally rare terms, "bc" and "abc".
        data = {"goal": "test", "candidates": {
            "A": {"mechanism": "ＡＢ", "test": "同"},
            "B": {"mechanism": "abc", "test": " 同 "},
            "C": {"prediction": "abc"},
        }}
        edge = self.graph(data)["edges"][0]
        weight = 1 + math.log(3 / 2)
        expected = round(1 / math.sqrt(1 + 2 * weight ** 2), 6)
        self.assertEqual(edge["fields"], {"mechanism": expected, "test": 1, "prediction": None})
        self.assertEqual(edge["lexical"], round((expected + 1) / 2, 6))

    def test_each_pair_once_preserving_unknown_fields_and_conflicting_predictions(self):
        result = self.graph(study())
        self.assertEqual([e["pair"] for e in result["edges"]],
                         [["H1", "H2"], ["H1", "H3"], ["H2", "H3"]])
        first, second, _ = result["edges"]
        self.assertEqual(first["fields"]["mechanism"], 1)
        self.assertLess(first["fields"]["prediction"], 1)
        self.assertIsNone(first["fields"]["test"])
        self.assertIsNone(second["lexical"])
        self.assertEqual(result["nearest"], {"H1": ["H2"], "H2": ["H1"], "H3": []})
        self.assertEqual(result["goal"], study()["goal"])

    def test_local_embeddings_can_find_paraphrases_but_cannot_define_families(self):
        data = study()
        data["vectors"] = {"H1": [3, 4], "H2": [-3, -4], "H3": [0, 2]}
        graph = self.graph(data)
        self.assertEqual(graph["nearest_by"], "embedding")
        self.assertEqual(graph["nearest"], {"H1": ["H3"], "H2": [], "H3": ["H1"]})
        self.assertEqual([edge["embedding"] for edge in graph["edges"]], [-1, 0.8, -0.8])
        self.assertIsNone(graph["edges"][1]["lexical"])

    def test_cosine_is_invariant_to_extreme_finite_vector_scales(self):
        data = study()
        data["vectors"] = {"H1": [5e-324, 5e-324], "H2": [5e-324, 5e-324],
                           "H3": [-1.73e308, -1.73e308]}
        self.assertEqual([e["embedding"] for e in self.graph(data)["edges"]], [1, -1, -1])

    def test_family_needs_every_pair_reviewed_and_similar_even_for_identical_text(self):
        data = study()
        data["candidates"] = {key: {"mechanism": "共同机制"} for key in ("A", "B", "C")}
        result = self.graph(data)
        self.assertEqual(result["nearest"]["B"], ["A", "C"])
        self.assertEqual(result["families"], [["A"], ["B"], ["C"]])
        data["reviews"] = [
            {"pair": ["B", "A"], "score": 4, "relation": "contrast", "reason": "预测相反"},
            {"pair": ["B", "C"], "score": 5, "relation": "equivalent", "reason": "观测等价"},
        ]
        result = self.graph(data)
        self.assertEqual(result["families"], [["A", "B"], ["C"]])
        self.assertEqual(result["edges"][0]["review"]["relation"], "contrast")
        self.assertIsNone(result["edges"][1]["review"])
        self.assertEqual(result["nodes"], ["A", "B", "C"])
        data["reviews"].append({"pair": ["A", "C"], "score": 4,
                                "relation": "complementary", "reason": "同一机制的两环"})
        self.assertEqual(self.graph(data)["families"], [["A", "B", "C"]])

    def test_malformed_vectors_reviews_and_duplicate_keys_cannot_silently_change_graph(self):
        review = {"pair": ["H1", "H2"], "score": 4, "relation": "contrast", "reason": "分叉"}
        invalid = [
            '{"goal":"a", "goal":"b", "candidates":{"H":{"test":"measure"}}}',
            {}, {"candidates": {"bad": {}}}, {"goal": " "}, {"candidates": {"X": "string"}},
            {"vectors": {"H1": [1]}}, {"vectors": {"H1": [1], "H2": [1, 1], "H3": [1]}},
            {"vectors": {"H1": [0], "H2": [1], "H3": [2]}},
            {"vectors": {"H1": [float("inf")], "H2": [1], "H3": [2]}},
            {"reviews": [review, {**review, "pair": ["H2", "H1"]}]},
            {"reviews": [{**review, "score": True}]},
            {"reviews": [{**review, "pair": ["H1", "H4"]}]},
            {"reviews": [{**review, "relation": "same?"}]},
        ]
        for index, patch in enumerate(invalid):
            with self.subTest(index=index):
                data = {**study(), **patch} if patch and isinstance(patch, dict) else patch
                self.graph(data, invalid=True)
