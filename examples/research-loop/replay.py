"""Check the synthetic measurements without the agent, its conclusions, or a network connection."""
import csv
import json
import re
import sys
from fractions import Fraction
from pathlib import Path


HERE = Path(__file__).resolve().parent


def require(test, reason):
    if not test:
        raise ValueError(reason)


def initial(text):
    rows = []
    for line in text.splitlines():
        fields = [part.strip() for part in line.strip("|").split("|")]
        if len(fields) == 5 and fields[1].isdecimal():
            short_n, short_hits, long_n, long_hits = map(int, fields[1:])
            rows.append({"短": (short_hits, short_n), "长": (long_hits, long_n)})
    require(len(rows) == 2, "need both retrieval methods")
    groups = ("短", "长")
    for row in rows:
        require(all(n > 0 and 0 <= h <= n for h, n in row.values()), "impossible count")
    rates = [{k: Fraction(*row[k]) for k in groups} for row in rows]
    overall = [Fraction(sum(h for h, _ in r.values()), sum(n for _, n in r.values())) for r in rows]
    standardized = [sum(r.values()) / 2 for r in rates]
    total_n = sum(n for row in rows for _, n in row.values())
    # Fill the unobserved cells in the original two batches with the extreme binary outcomes.
    low = sum(rows[1][k][0] - rows[0][k][0] - rows[1][k][1] for k in groups)
    high = sum(rows[1][k][0] + rows[0][k][1] - rows[0][k][0] for k in groups)
    summary = dict(overall_pct=[float(v * 100) for v in overall],
                   change_pp=float((overall[1] - overall[0]) * 100),
                   within_pp={k: float(100 * (rates[1][k] - rates[0][k])) for k in groups},
                   equal_weights_pct=[float(v * 100) for v in standardized],
                   possible_paired_change_pp=[float(Fraction(n, total_n) * 100) for n in (low, high)])
    return rows, summary


def paired(rows, text):
    labels = ("直接检索", "拆分合并")
    groups = ("短", "长")
    entries = {}
    data = list(csv.reader(text.splitlines()))
    require(data[1] == ["原批次", "题长", "两法均命中", "仅直接命中", "仅拆分命中", "均未命中"],
            "wrong endpoint order")
    for name, group, *counts in data[2:]:
        require(name in labels and group in groups and (name, group) not in entries, "unknown or repeated cell")
        a, b, c, d = map(int, counts)
        require(min(a, b, c, d) >= 0, "negative hit count")
        i = labels.index(name)
        require((a + (b, c)[i], a + b + c + d) == rows[i][group], "pairing does not reproduce original row")
        entries[name, group] = (a, b, c, d)
    require(len(entries) == 4, "incomplete follow-up")

    def summarize(cells):
        a, b, c, d = (sum(col) for col in zip(*cells, strict=True))
        n = a + b + c + d
        return dict(n=n, hits=[a + b, a + c], discordant=[b, c], change_pp=float(Fraction(c - b, n) * 100))

    return {group: summarize([entries[name, group] for name in labels]) for group in groups} | {
        "total": summarize(entries.values())}


def calibration(text):
    pairs = [(int(x), int(y)) for x, y in re.findall(r"参考值\s+(\d+)\s+装置读数\s+(\d+)", text)]
    require(len(pairs) == 3 and len(set(x for x, _ in pairs)) == 3, "need three distinct reference values")
    (u, p), (v, q), (w, r) = pairs
    gain = Fraction(q - p, v - u)
    intercept = p - gain * u
    residual = r - (intercept + gain * w)
    # For positive references all intervals [(y-d)/x, (y+d)/x] must intersect.
    # The tightest two endpoints give a lower bound. Verify it is attained.
    require(all(x > 0 for x, _ in pairs), "positive references required")
    delta = max(Fraction(y * a - b * x, x + a) for x, y in pairs for a, b in pairs)
    k = max((y - delta) / x for x, y in pairs)
    require(max(abs(y - k * x) for x, y in pairs) == delta, "infeasible threshold")
    return dict(slope=str(gain), intercept=str(intercept), check_residual=str(residual),
                exact_ratios=[str(Fraction(y, x)) for x, y in pairs],
                min_common_error_for_pure_gain=str(delta), example_gain=str(k))


def evaluate():
    rows, summary = initial((HERE / "汇总.md").read_text(encoding="utf-8-sig"))
    update = json.loads((HERE / "update.json").read_text(encoding="utf-8"))
    second = paired(rows, update["sources"]["补充配对表"])
    instrument = calibration((HERE / "读数.md").read_text(encoding="utf-8-sig"))
    return dict(initial=summary, paired=second, calibration=instrument)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(evaluate(), indent=2, ensure_ascii=False))
