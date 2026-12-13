"""Independently reconstruct the locked predictions and verify component attribution."""

import hashlib
import heapq
from fractions import Fraction

from ..files import digest, parse_json
from .policy import PREDICTOR, Case
from .session import Session


def reference(case: Case, phase: str, row: dict) -> tuple[list[int], float]:
    """Do not use the predictor, its payload builder, or its scoring routine."""
    if phase in ("baseline", "screen"):
        train, test = case.rules.subset_train, case.rules.subset_validation
    else:
        train, test = case.split.train + case.split.validation, case.split.test
    if (train != row["train_ids"] or test != row["target_ids"] or set(train).intersection(test)
            or row["k"] not in case.rules.neighbors or row["seed"] not in case.plan.seeds
            or row["space"] not in ("x", "xz")):
        raise ValueError("audit split or method mismatch")
    k, seed = row["k"], row["seed"]
    fields = tuple(row["space"])
    totals, error = [], Fraction()
    for key in test:
        query = case.rows[key]

        def order(name):
            sample = case.rows[name]
            distance = sum(pow(getattr(query, axis) - getattr(sample, axis), 2) for axis in fields)
            rank = hashlib.sha256((str(seed) + "/" + name).encode()).hexdigest()
            return distance, rank

        nearest = heapq.nsmallest(k, train, key=order)
        total = sum(case.rows[name].y for name in nearest)
        totals.append(total)
        error += abs(Fraction(total, k) - query.y)
    return totals, round(float(error / len(test)), 8)


def attribution(original: list[float], tuned: list[float], removed: list[float],
                candidate: list[float], minimum: float) -> dict:
    def delta(left, right):
        return [round(a - b, 8) for a, b in zip(left, right, strict=True)]

    gain = delta(original, candidate)
    generic = delta(original, tuned)
    residual = delta(tuned, candidate)
    component = delta(removed, candidate)
    if min(gain + residual + component) >= minimum:
        outcome = "attributed_within_protocol"
    elif max(gain) <= 0:
        outcome = "refuted"
    elif min(gain) >= minimum and (max(residual) <= 0 or max(component) <= 0):
        outcome = "not_attributed"
    else:
        outcome = "insufficient_evidence"
    return {"outcome": outcome, "vs_baseline": gain, "tuning_only": generic,
            "vs_tuned_control": residual, "remove_z_cost": component}


def inspect(session: Session) -> dict:
    case = session.case
    issues, count = [], 0
    if digest(case.code["worker.py"]) != PREDICTOR:
        issues.append("baseline_digest")
    for phase, rows in session.trials.items():
        for i, (row, log) in enumerate(zip(rows, session.captures[phase], strict=True)):
            prefix = f"{phase}/{i}"
            if row["status"] != "ok":
                issues.append(f"{prefix}/execution_failed")
                continue
            totals, metric = reference(case, phase, row)
            if parse_json(log.stdout or "") != {"sums": totals}:
                issues.append(f"{prefix}/prediction_mismatch")
            if row["mae"] != metric:
                issues.append(f"{prefix}/metric_mismatch")
            count += 1
    final, rerun = session.trials["final"], session.trials["audit"]
    fields = ("space", "k", "seed", "dataset", "input_sha256", "mae")
    for i, (first, second) in enumerate(zip(final, rerun, strict=True)):
        if any(first[k] != second[k] for k in fields):
            issues.append(f"audit/{i}/rerun_mismatch")
        if session.captures["final"][i].stdout != session.captures["audit"][i].stdout:
            issues.append(f"audit/{i}/output_changed")
    verification = {"issues": issues, "recomputed_trials": count, "rerun_trials": len(rerun)}
    if issues:
        failed = any(e.endswith("execution_failed") for e in issues)
        return {**verification, "outcome": "execution_failed" if failed else "integrity_failure"}

    def values(space: str, k: int) -> list[float]:
        subset = [r for r in final if (r["space"], r["k"]) == (space, k)]
        if [s["seed"] for s in subset] != case.plan.seeds:
            raise ValueError("missing paired observations in final batch")
        return [r["mae"] for r in subset]

    selection = session.results["screen"]
    a, b = selection["selected_k"], selection["control_k"]
    result = attribution(values("x", case.rules.baseline_k), values("x", b), values("x", a),
                         values("xz", a), case.rules.min_gain)
    return {**verification, **result, "seeds": case.plan.seeds, "minimum": case.rules.min_gain}
