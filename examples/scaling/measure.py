"""Verify every assigned run before scoring its frozen checkpoints. Never dispatch work."""
import argparse
import math
import re
from collections import Counter
import sys
from pathlib import Path
from statistics import mean

sys.path.insert(0, str(Path(__file__).resolve().parent))
import matrix
from ledger import require
from tournament import contenders


def reveal(design, problem):
    task = design["problems"][problem]
    expected = matrix.read(matrix.HERE / "outcomes.json")[problem]["values"]
    rules = {"sequence": lambda a, b: 3 + 2*a + b + 2*min(a, b),
             "mixture": lambda x, y, n, m: 2 + (x*n + y*m)/(n+m)}
    rule = rules[problem]
    require(all(rule(*x) == y for *x, y in task["observations"]), "training data changed")
    require({f"Q{i}": rule(*x) for i, x in enumerate(task["cases"], 1)} == expected,
            "outcome transcription error")
    return expected


def values(answer, truth):
    rows = answer.get("forecasts", []) if answer else []
    if sorted(row["case_id"] for row in rows) != sorted(truth):
        return None
    numbers = {}
    for row in rows:
        text = row["value"].strip()
        if not re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][+-]?\d+)?", text, re.ASCII):
            return None
        value = float(text)
        if not math.isfinite(value):
            return None
        numbers[row["case_id"]] = value
    return numbers


def leaders(sample):
    table = sample.get("standings") or {}
    if len(table.get("groups", [])) != 1 or table["unrated"]:
        return []
    return contenders(table)


def recurrence(rows, cutoff=10):
    before = [row["errors"] for row in rows if row["at"] <= cutoff and row["errors"] is not None]
    old = set().union(*before)
    later = next((row for row in rows if row["at"] > cutoff), None)
    matched = None
    reason = None
    if not before:
        reason = "invalid or missing early forecast"
    elif not old:
        reason = "no initial error"
    elif not later:
        reason = "no later proposal"
    elif later["errors"] is None:
        reason = "invalid later forecast"
    else:
        matched = len(old & later["errors"])
    return dict(initial=len(old), repeated=matched, reason=reason,
                fraction=matched / len(old) if matched is not None else None,
                received_feedback=bool(later["exposure"]) if later else None,
                first_later=later["at"] if later else None)


def proposals(calls, design, truth):
    tol = design["error_tolerance"]

    def sign(x):
        return 1 if x > tol else -1 if x < -tol else 0

    for call in calls:
        packet = call["packet"]
        if call["status"] != "done" or packet["action"] not in ("generate", "evolve", "single"):
            continue
        predicted = values(call["result"], truth)
        mae, errors, signature = None, None, None
        if predicted:
            differences = {k: v - truth[k] for k, v in predicted.items()}
            mae = mean(map(abs, differences.values()))
            errors = {(k, sign(v)) for k, v in differences.items() if sign(v)}
            signature = tuple(sign(predicted[a] - predicted[b]) for a, b in design["signature_pairs"])
        yield dict(at=call["id"], job=call["job"], errors=errors, mae=mae,
                   exposure=packet["feedback_version"], signature=signature)


def grade(sample, calls, design, truth):
    """Only use results and eligible versions visible at this checkpoint."""
    rows = list(proposals(calls, design, truth))
    good = [row for row in rows if row["mae"] is not None]
    useful = {r["signature"] for r in good if r["mae"] <= design["error_tolerance"]}
    children = []
    if "answer" in sample:
        require(sample["rounds"] == len(rows) and sample["answer"] == calls[-1]["result"],
                "single checkpoint mismatch")
        selected = [rows[-1]["mae"]] if rows else []
    else:
        calls_by_job = {call["job"]: call for call in calls if call["status"] == "done"}
        scores = {row["job"]: row["mae"] for row in rows}
        by_id = {}
        for key, idea in sample.get("ideas", {}).items():
            require(idea["proposal"] == calls_by_job[idea["job"]]["result"], "changed frozen proposal")
            by_id[key] = scores[idea["job"]]
        selected = [by_id[k] for k in leaders(sample)]
        for key, idea in sample.get("ideas", {}).items():
            if not idea["parents"]:
                continue
            parents = [by_id[k] for k in idea["parents"]]
            delta = None if None in [by_id[key], *parents] else by_id[key] - min(parents)
            children.append(dict(id=key, mae=by_id[key], parents=parents, delta_vs_best_parent=delta,
                                 kind=sample["contributions"][key]["kind"]))
    return dict(recommended_mae=mean(selected) if selected and None not in selected else None,
                best_seen_mae=min((r["mae"] for r in good), default=None),
                proposals=len(rows), invalid=len(rows)-len(good), useful_signatures=len(useful),
                multiple=int(len(useful) >= 2), children=children,
                recurrence=recurrence(rows, design["points"][1]))


def usage(calls):
    receipts = [c["receipt"] or {} for c in calls]
    tools = Counter()
    for row in receipts:
        tools.update(row.get("tools", {}))
    start = min((c["started"] for c in calls), default=0)
    last = max((c["ended"] or c["started"] for c in calls), default=0)
    return dict(calls=len(calls), failed=sum(c["status"] != "done" for c in calls),
                reported_tokens=sum(r.get("tokens", 0) for r in receipts),
                cached_input_tokens=sum(r.get("cached_input_tokens", 0) for r in receipts),
                unmetered=sum("tokens" not in r for r in receipts), tools=tools,
                tool_receipts=sum("tools" in r for r in receipts),
                wall_seconds=round(last - start, 3),
                worker_seconds=round(sum((c["ended"] or c["started"]) - c["started"] for c in calls), 3))


def points(run, design, trial):
    problem, repeat, arm = trial
    truth = reveal(design, problem)
    frozen = {p["usage"]["calls"]: p for p in run["samples"]}
    status = run["status"]["status"]
    total = len(run["calls"])
    rows = []
    for n in design["points"]:
        early = n > total and status in {"complete", "insufficient"}
        cutoff = total if early else n
        calls = run["calls"][:cutoff]
        sample = frozen.get(cutoff)
        row = dict(problem=problem, repeat=repeat, arm=arm, at=n, status=status, **usage(calls))
        if sample is None:
            row.update(availability="missing", exact=False)
        else:
            row.update(availability="early" if early else "frozen", exact=not early,
                       **grade(sample, calls, design, truth))
        rows.append(row)
    return rows


def pairs(rows, left, right, metric, *, exact=False):
    def select(group):
        return {(r["problem"], r["repeat"]): r for r in rows if (r["arm"], r["at"]) == group}

    def result(r):
        if exact and not r["exact"]:
            return None
        if metric == "recurrence":
            return r.get(metric, {}).get("fraction")
        return r.get(metric)

    a, b = select(left), select(right)
    require(a.keys() == b.keys(), "missing assigned trial")
    records, deltas = [], []
    for key in sorted(a):
        x, y = result(a[key]), result(b[key])
        delta = None if None in (x, y) else x - y
        if delta is not None:
            deltas.append(delta)
        records.append(dict(problem=key[0], repeat=key[1], left=x, right=y, delta=delta))
    return dict(left=left, right=right, metric=metric, exact_only=exact,
                assigned=len(a), valid=len(deltas), mean_delta=mean(deltas) if deltas else None,
                negative=sum(x < 0 for x in deltas), positive=sum(x > 0 for x in deltas),
                zero=deltas.count(0), records=records)


def comparisons(rows, design):
    _, before, after = design["points"]
    for exact in [False, True]:
        for arm in design["arms"]:
            yield pairs(rows, (arm, after), (arm, before), "recommended_mae", exact=exact)
            if arm == "full":
                continue
            for at in [before, after]:
                for metric in ("recommended_mae", "useful_signatures", "multiple"):
                    yield pairs(rows, ("full", at), (arm, at), metric, exact=exact)
        yield pairs(rows, ("full", after), ("no-meta", after), "recurrence", exact=exact)


def collect(root):
    design = matrix.locked(True)
    plan = matrix.read(root / "manifest.json")
    require(plan["lock"] == matrix.read(matrix.HERE / "lock.json")
            and plan["schedule"] == [matrix.label(t) for t in matrix.schedule(design)]
            and plan["provider"] in ("codex", "fixture"), "wrong manifest")
    rows = []
    for trial in matrix.schedule(design):
        folder = root / matrix.label(trial)
        run = matrix.snapshot(folder)
        matrix.verify(run, trial, design, plan)
        rows.extend(points(run, design, trial))
    return dict(provider=plan["provider"], model=plan["model"], design=design["id"],
                outcomes=rows, comparisons=list(comparisons(rows, design)))


def summary(results):
    final = max(row["at"] for row in results["outcomes"])
    rows = [row for row in results["outcomes"] if row["at"] == final]
    print("provider", results["provider"], "trials", len(rows),
          "calls", sum(row["calls"] for row in rows), "unmetered", sum(row["unmetered"] for row in rows))
    print("task / repeat / group / cutoff / calls / availability / recommended MAE / best / signatures")
    for row in results["outcomes"]:
        print(*(row.get(k) for k in ("problem", "repeat", "arm", "at", "calls", "availability",
                                     "recommended_mae", "best_seen_mae", "useful_signatures")))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--out", type=Path, help="new file for complete per-trial, pair and resource records")
    args = parser.parse_args()
    results = collect(args.folder)
    if args.out:
        matrix.write(args.out, results)
    summary(results)
