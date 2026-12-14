import unittest

from crux.tournament import choose_pair, direction, points, leaders, outcome


def pool():
    return {f"H{i}": {"id": f"H{i}", "created":i, "status": "active", "elo":1200,
                       "games":1, "wins":0} for i in range(1, 5)}


class Tournament(unittest.TestCase):
    def test_both_original_markers_and_no_fallback(self):
        self.assertEqual(direction("better idea: 1"), 1)
        self.assertEqual(direction("Because it tests the claim.\nbetter hypothesis: 2."), 2)
        for invalid in ("1 is good", "better hypothesis: 1\nbetter idea: 2",
                        "better idea: 3", "better idea: 1 but uncertain", "abstain"):
            self.assertIsNone(direction(invalid))
        self.assertEqual(points(1200, 1200), (1212, 1188))
        self.assertEqual(outcome(["H1", "H2"]), ("disputed", None))
        self.assertEqual(outcome(["H1", None]), ("invalid", None))
        self.assertEqual(outcome(["H2", "H2"]), ("scored", "H2"))

    def test_coverage_then_semantic_neighbor_then_top_debate(self):
        ideas = pool()
        ideas["H4"]["games"] = 0
        self.assertNotIn("H4", leaders(ideas))
        edges = {f"H{i}|H{j}": {"score": 99 if i == 2 and j == 4 else 1}
                 for i in range(1, 5) for j in range(i+1, 5)}
        first = choose_pair(ideas, [], edges, top=2, floor=1, cap=4)
        self.assertEqual(set(first["pair"]), {"H2", "H4"})
        self.assertEqual(first["mode"], "pairwise")
        ideas["H4"]["games"] = 1
        second = choose_pair(ideas, [], edges, top=2, floor=1, cap=4)
        self.assertEqual(second["mode"], "ranking_debate")
        self.assertEqual(set(second["pair"]), {"H1", "H2"})
        for x in ideas.values():
            x["games"] = 4
        self.assertIsNone(choose_pair(ideas, [], edges, top=2, floor=1, cap=4))
