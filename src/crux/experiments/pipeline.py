"""Stage gates for the bounded, pre-registered CPU experiment."""

from .policy import Case
from .session import Session
from .trials import batch

PHASES = ("baseline",)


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


def run(case: Case, target: str, authorization: dict | None = None) -> Session:
    if target not in (*PHASES, "verify"):
        raise ValueError("unknown experiment phase")
    if target != "verify" and authorization is None:
        raise ValueError("explicit approval required")
    session = Session(case, authorization, target == "baseline")
    session.step("baseline", batch(case, [("x", case.rules.baseline_k)], "subset"),
                 lambda rows: baseline(case, rows), target == "baseline")
    return session
