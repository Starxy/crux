from unittest import TestCase

from crux.experiments.worker import predict


class PredictorTests(TestCase):
    def test_nearest_neighbors_and_component(self):
        train = [["a", 0, 0, 0], ["b", 1, 30, 31], ["c", 4, 0, 4]]
        target = [[1, 0], [2, 30]]
        self.assertEqual(predict(train, target, "x", 1, 7)["sums"], [31, 31])
        self.assertEqual(predict(train, target, "xz", 1, 7)["sums"], [0, 31])
        self.assertEqual(predict(train, target, "x", 3, 7)["sums"], [35, 35])

    def test_ties_follow_seed_independent_of_input_order(self):
        train = [["a", 0, 0, 3], ["b", 0, 1, 4]]
        answers = set()
        for seed in range(12):
            result = predict(train, [[0, 1]], "x", 1, seed)
            self.assertEqual(result, predict(train[::-1], [[0, 1]], "x", 1, seed))
            answers.update(result["sums"])
        self.assertEqual(answers, {3, 4})

    def test_invalid_neighborhood_rejected(self):
        for k, space in [(0, "x"), (2, "xz"), (1, "other")]:
            with self.assertRaisesRegex(ValueError, "neighborhood"):
                predict([["a", 0, 0, 0]], [[1, 2]], space, k, 7)
