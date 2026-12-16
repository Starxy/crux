"""Descriptive checks for the 2026-12-16 report. No dispatch or reranking."""
import sys
from collections import Counter
from fractions import Fraction
from pathlib import Path

SCALING = Path(__file__).resolve().parents[1] / "examples" / "scaling"
sys.path.insert(0, str(SCALING))
import matrix
import measure
import recording


def predictions(proposal):
    return {row["case_id"]: Fraction(row["value"]) for row in proposal["forecasts"]}


def summarize(design, trial, run, matches):
    target = measure.reveal(design, trial[0])
    bound = design["error_tolerance"]
    last = measure.points(run, design, trial)[-1]
    if last["availability"] == "missing":
        print(matrix.label(trial), "missing", last["calls"], "dispatch(es)")
        return None

    rows = []
    seen = set()
    for call in run["calls"]:
        packet = call["packet"]
        if call["status"] != "done" or packet["action"] not in ("generate", "evolve"):
            continue
        values = predictions(call["result"])
        error = sum(abs(values[q] - y) for q, y in target.items()) / len(target)
        diffs = [values[a] - values[b] for a, b in design["signature_pairs"]]
        signature = tuple((v > bound) - (v < -bound) for v in diffs)
        if error <= bound and signature not in seen:
            seen.add(signature)
            if len(seen) == 2:
                print(matrix.label(trial), "second direction at", call["id"],
                      packet["action"], "feedback version", packet["feedback_version"], "MAE", error)
        rows.append((call["id"], values, error, signature))

    sample = run["samples"][-1]
    table = sample["standings"]
    by_id = {key: predictions(idea["proposal"]) for key, idea in sample["ideas"].items()}
    for match in table["matches"]:
        a, b = match["pair"]
        matches["same" if by_id[a] == by_id[b] else "different", match["status"]] += 1

    if len(seen) != last["useful_signatures"] or len(rows) != last["proposals"]:
        raise ValueError(f"forecast or signature mismatch for {trial}")
    return {
        "early": sum(i in (2, 3) for i, *_ in rows),
        "early_perfect": sum(i in (2, 3) and y == target for i, y, *_ in rows),
        "later": sum(i > 3 for i, *_ in rows),
        "later_perfect": sum(i > 3 and y == target for i, y, *_ in rows),
        "multiple": int(len(seen) >= 2),
        "strict_mae": int(len({s for _, _, e, s in rows if e <= Fraction(1, 2)}) >= 2),
        "distinct_vectors": int(len({tuple(sorted(y.items())) for _, y, e, _ in rows
                                     if e <= bound}) >= 2),
        "eligible": len(sample["eligible"]),
        "unrated": len(table["unrated"]),
        "calls": last["calls"],
        "tokens": last["reported_tokens"],
    }


def main():
    design = matrix.locked(True)
    plan, load = recording.source(SCALING / "real-v1.json.gz")
    matches, actions = Counter(), Counter()
    results = {arm: {} for arm in design["arms"]}
    for trial, run in recording.trials(design, plan, load):
        actions.update(c["packet"]["action"] for c in run["calls"])
        row = summarize(design, trial, run, matches)
        if row is not None:
            problem, repeat, arm = trial
            results[arm][problem, repeat] = row
    print("Dispatched actions", dict(actions))
    print("Forecast agreement and judgement", dict(matches))
    for arm, rows in results.items():
        totals = Counter()
        for row in rows.values():
            totals.update(row)
        print(arm, "completed", len(rows), dict(totals))
        if arm == "full":
            continue
        paired = rows.keys() & results["full"].keys()
        for side in ("full", arm):
            print(side, "on", len(paired), "shared completions",
                  {key: sum(results[side][k][key] for k in paired)
                   for key in ("multiple", "calls", "tokens")})


if __name__ == "__main__":
    main()
