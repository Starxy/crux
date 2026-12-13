"""Stage gates for the bounded, pre-registered CPU experiment."""

from .integrity import inspect
from .policy import Case
from .session import Session
from .trials import batch

PHASES = ("baseline", "screen", "final", "audit")


def baseline(case: Case, rows: list[dict]):
    obtained = [r["mae"] for r in rows]
    expected = case.rules.expected_mae
    if None in obtained:
        outcome = "execution_failed"
    elif obtained != expected:
        outcome = "baseline_mismatch"
    else:
        outcome = "reproduced"
    return {"outcome": outcome, "expected_mae": expected, "observed_mae": obtained,
            "seeds": case.plan.seeds, "errors": [r["status"] for r in rows if r["status"] != "ok"]}


def average(values: list[float]) -> float:
    return round(sum(values) / len(values), 8)


def scores(rows: list[dict], space: str, k: int) -> list[float | None]:
    return [r["mae"] for r in rows if r["space"] == space and r["k"] == k]


def differences(left: list[float], right: list[float]) -> list[float]:
    return [round(x - y, 8) for x, y in zip(left, right, strict=True)]


def classify(gains: list[float], threshold: float) -> str:
    if min(gains) >= threshold:
        return "observed_gain"
    if max(gains) <= 0:
        return "refuted"
    return "insufficient_evidence"


def screen(case: Case, rows: list[dict]) -> dict:
    # An incomplete sweep changes the search budget. Do not select from survivors.
    methods = []
    for space in ("x", "xz"):
        for k in case.rules.neighbors:
            vector = scores(rows, space, k)
            if len(vector) != len(case.plan.seeds):
                raise ValueError("incomplete candidate sweep")
            methods.append({"space": space, "k": k, "mae": vector,
                            "mean": None if None in vector else average(vector)})
    if any(m["mean"] is None for m in methods):
        for item in methods:
            item["decision"] = "repair_required" if item["mean"] is None else "withheld"
        return {"outcome": "execution_failed", "methods": methods, "locked": []}

    def order(m):
        return m["mean"], m["k"]

    control = min((m for m in methods if m["space"] == "x"), key=order)
    original = scores(rows, "x", case.rules.baseline_k)
    eligible = []
    for item in methods:
        if item["space"] == "x":
            item["decision"] = "tuned_control" if item is control else "comparison_only"
            continue
        item["vs_baseline"] = differences(original, item["mae"])
        item["vs_control"] = differences(control["mae"], item["mae"])
        status = classify(item["vs_baseline"] + item["vs_control"], case.rules.min_gain)
        item["decision"] = status
        if status == "observed_gain":
            eligible.append(item)
    if not eligible:
        refuted = all(m["decision"] == "refuted" for m in methods if m["space"] == "xz")
        return {"outcome": "refuted" if refuted else "insufficient_evidence", "methods": methods,
                "locked": []}
    chosen = min(eligible, key=order)
    for item in eligible:
        item["decision"] = "promoted" if item is chosen else "lower_priority"
    # All test inputs, including the removal control and independent rerun, are fixed here.
    locked = list(dict.fromkeys([("x", case.rules.baseline_k), ("x", control["k"]),
                                 ("xz", chosen["k"]), ("x", chosen["k"])]))
    return {"outcome": "selected", "methods": methods, "control_k": control["k"],
            "selected_k": chosen["k"], "locked": [list(item) for item in locked]}


def final(case: Case, selection: dict, rows: list[dict]) -> dict:
    if any(r["status"] != "ok" for r in rows):
        return {"outcome": "execution_failed", "errors": [r["status"] for r in rows if r["status"] != "ok"]}
    candidate = scores(rows, "xz", selection["selected_k"])
    vs_original = differences(scores(rows, "x", case.rules.baseline_k), candidate)
    vs_control = differences(scores(rows, "x", selection["control_k"]), candidate)
    return {"outcome": classify(vs_original + vs_control, case.rules.min_gain),
            "seeds": case.plan.seeds, "selected_k": selection["selected_k"], "control_k": selection["control_k"],
            "candidate_mae": candidate, "vs_baseline": vs_original, "vs_control": vs_control,
            "pending_audit": True}


def continue_to(session: Session, target: str, name: str, permitted: bool) -> bool:
    if target != "verify":
        if PHASES.index(name) > PHASES.index(target):
            return False
        if not permitted:
            raise ValueError(f"previous decision does not permit {name}")
        return True
    exists = (session.path / name).exists()
    if exists and not permitted:
        raise ValueError("unexpected phase after stop")
    if not exists:
        for later in PHASES[PHASES.index(name):]:
            if (session.path / later).exists() or (session.path / f"{later}.claim.json").exists():
                raise ValueError("incomplete phase or reservation, do not automatically relaunch")
    return exists


def run(case: Case, target: str, authorization: dict | None = None) -> Session:
    if target not in (*PHASES, "verify"):
        raise ValueError("unknown experiment phase")
    if target != "verify" and authorization is None:
        raise ValueError("explicit approval required")
    session = Session(case, authorization, target == "baseline")
    result = session.step("baseline", batch(case, [("x", case.rules.baseline_k)], "subset"),
                          lambda rows: baseline(case, rows), target == "baseline")
    if not continue_to(session, target, "screen", result["outcome"] == "reproduced"):
        return session
    candidates = [(space, k) for space in ("x", "xz") for k in case.rules.neighbors
                  if (space, k) != ("x", case.rules.baseline_k)]
    selection = session.step("screen", batch(case, candidates, "subset"),
                             lambda rows: screen(case, session.trials["baseline"] + rows), target == "screen")
    if not continue_to(session, target, "final", selection["outcome"] == "selected"):
        return session
    locked = [(space, k) for space, k in selection["locked"]]
    result = session.step("final", batch(case, locked, "full"),
                          lambda rows: final(case, selection, rows), target == "final")
    if continue_to(session, target, "audit", result["outcome"] != "execution_failed"):
        session.step("audit", batch(case, locked, "full"), lambda _: inspect(session), target == "audit")
    return session
