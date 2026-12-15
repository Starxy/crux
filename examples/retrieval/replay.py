"""Reproduce the descriptive comparison in the retrieval example, offline."""

import csv
from fractions import Fraction
from pathlib import Path


def rates(period):
    with Path(__file__).with_name("summary.csv").open(encoding="utf-8", newline="") as f:
        rows = [r for r in csv.DictReader(f) if r["period"] == period]
    total = sum(int(r["queries"]) for r in rows)
    weights = {r["group"]: Fraction(int(r["queries"]), total) for r in rows}
    hits = {r["group"]: Fraction(int(r["hits"]), int(r["queries"])) for r in rows}
    assert len(rows) == len(weights) == 2 and sum(weights.values()) == 1
    return weights, hits


def average(weights, hits):
    assert weights.keys() == hits.keys()
    return 100 * sum(weights[g] * hits[g] for g in weights)


if __name__ == "__main__":
    w0, p0 = rates("before")
    w1, p1 = rates("after")
    equal = dict.fromkeys(w0, Fraction(1, len(w0)))
    before = average(w0, p0)
    reweighted = average(w1, p0)
    after = average(w1, p1)
    print("Observed rates (%):", before, after)
    print("Before at after-period weights (%):", reweighted)
    print("Composition, within-group and total change (percentage points):",
          reweighted - before, after - reweighted, after - before)
    print("Equal weights (%):", average(equal, p0), average(equal, p1))
    assert (before, reweighted, after) == (54, 86, 76)
    assert (average(equal, p0), average(equal, p1)) == (70, 60)
    assert all(100 * (p1[g] - p0[g]) == -10 for g in p0)
