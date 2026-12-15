"""Recheck the frozen timing problem and compare every revision with its strongest parent."""
import argparse
from fractions import Fraction
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def reference():
    task = read(HERE / "study.json")
    known = task["sources"]["计时表"].splitlines()[2:]
    target = read(HERE / "holdout.json")

    def actual(n, p):
        return 6 + 3 * ((n + p - 1) // p)

    for row in known:
        n, p, t = map(int, row.split(","))
        if t != actual(n, p) or t != 6 + 3 * Fraction(n, p):
            raise ValueError("training records differ from the two stipulated mechanisms")
    expected = {}
    for key, case in task["cases"].items():
        n, p = map(int, re.fullmatch(r"n=(\d+), p=(\d+)", case).groups())
        expected[key] = actual(n, p)
    if expected != target["values"] or len(expected) != 6:
        raise ValueError("incorrect held-out values")
    return expected


def compare(ideas):
    expected = reference()

    def loss(proposal):
        rows = proposal["forecasts"]
        if sorted(row["case_id"] for row in rows) != sorted(expected):
            return None
        values = {}
        for row in rows:
            value = row["value"].strip()
            if not re.fullmatch(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)", value):
                return None
            values[row["case_id"]] = Fraction(value)
        return sum(abs(values[k] - t) for k, t in expected.items()) / len(expected)

    draft = loss(read(HERE / "prior.json")["candidate"])
    scores = {key: loss(item["proposal"]) for key, item in ideas.items()}
    rows = {}
    for key, item in ideas.items():
        parents = [scores[name] for name in item["parents"]]
        score = scores[key]
        delta = None
        if parents and None not in [score, *parents]:
            delta = float(score - min(parents))
        rows[key] = dict(mae=None if score is None else float(score), parents=item["parents"],
                         delta=delta, against_draft=None if score is None else float(score - draft))
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("record", nargs="?", type=Path, help="exported run or a public selection of its proposals")
    args = parser.parse_args()
    candidate = read(HERE / "prior.json")["candidate"]
    if args.record:
        record = read(args.record)
        ideas = record["state"]["research"]["ideas"] if "state" in record else record["ideas"]
        if ideas["H000001"]["proposal"] != candidate:
            raise ValueError("not the original draft")
    else:
        ideas = {"H000001": dict(proposal=candidate, parents=[])}
    print(json.dumps(compare(ideas), ensure_ascii=False, indent=2, allow_nan=False))
