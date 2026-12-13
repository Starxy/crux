"""The controller alone holds target labels and computes mean absolute error."""

from .policy import Case


def evaluate(case: Case, ids: list[str], k: int, output: dict) -> float:
    if not isinstance(output, dict) or set(output) != {"sums"}:
        raise ValueError("expected sums only")
    sums = output["sums"]
    if (not isinstance(sums, list) or len(sums) != len(ids)
            or any(type(n) is not int or abs(n) > k * 100_000 for n in sums)):
        raise ValueError("invalid prediction count or range")
    errors = [abs(n - k * case.rows[key].y) for n, key in zip(sums, ids, strict=True)]
    return round(sum(errors) / (k * len(ids)), 8)
