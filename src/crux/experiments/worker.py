"""Pinned, standard-library-only k-nearest-neighbor predictor for numeric CPU trials.

The parent sends training labels but no target labels or scoring rules. Nothing in the
payload names a file, executable, Python object or expression.
"""

import hashlib
import json
import sys


def predict(train, predict, space, k, seed):
    if space not in ("x", "xz") or not 1 <= k <= min(25, len(train)):
        raise ValueError("unsupported neighborhood")
    ties = [hashlib.sha256(f"{seed}/{key}".encode()).digest() for key, *_ in train]
    sums = []
    for x, z in predict:
        neighbors = []
        for (_, xi, zi, yi), tie in zip(train, ties, strict=True):
            distance = (x - xi) ** 2
            if space == "xz":
                distance += (z - zi) ** 2
            neighbors.append((distance, tie, yi))
        neighbors.sort()
        # The exact prediction is the sum divided by k, without intermediate rounding.
        sums.append(sum(y for _, _, y in neighbors[:k]))
    return {"sums": sums}


if __name__ == "__main__":
    print(json.dumps(predict(**json.load(sys.stdin))))
