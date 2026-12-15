"""Compare stated point forecasts without reading observations, ranking or choosing a winner."""
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from math import comb
import re

from tournament import admitted

NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")


def point(text):
    """Do not round, infer a unit, or treat a missing value as a prediction."""
    if not text:
        return None
    text = text.replace("−", "-")
    if not NUMBER.fullmatch(text):
        return None
    try:
        value = Decimal(text)
    except InvalidOperation:
        return None
    return value if value.is_finite() else None


def contrasts(r):
    cases = sorted(r["study"].get("cases", {}))
    if not cases:
        return None
    ids, _ = admitted(r)
    if len(ids) < 2:
        return None

    raw = {}
    for key in ids:
        readings = raw[key] = {}
        for row in r["ideas"][key]["proposal"].get("forecasts", []):
            case = row["case_id"]
            readings[case] = row["value"].strip() if case not in readings else None

    columns, manual = {}, {}
    for case in cases:
        values = {key: point(raw[key].get(case)) for key in ids}
        missing = [key for key, value in values.items() if value is None]
        if missing:
            manual[case] = missing
        else:
            columns[case] = values

    # Count each distinct vector once. Preserve the versions even when their values coincide.
    profiles = defaultdict(list)
    if columns:
        for key in ids:
            profiles[tuple(column[key] for column in columns.values())].append(key)
    pairs = comb(len(profiles), 2)
    shared, differences = {}, {}
    for case, values in columns.items():
        groups = defaultdict(list)
        for versions in profiles.values():
            groups[values[versions[0]]].append(versions)
        if len(groups) == 1:
            shared[case] = raw[ids[0]][case]
            continue
        separated = pairs - sum(comb(len(group), 2) for group in groups.values())
        entries = [dict(versions=sorted(k for versions in group for k in versions),
                        value=raw[group[0][0]][case]) for group in groups.values()]
        differences[case] = dict(separated_pairs=separated, groups=entries)

    best = max((row["separated_pairs"] for row in differences.values()), default=0)
    return dict(eligible=ids, profiles=list(profiles.values()), pairs=pairs, shared=shared, manual=manual,
                differences=differences,
                most_separating=[key for key, row in differences.items() if row["separated_pairs"] == best])


def for_pair(data, pair):
    """Among cases that actually separate this pair, prefer those covering more other forecasts."""
    if not data or not set(pair) <= set(data["eligible"]):
        return []
    scores = {case: row["separated_pairs"] for case, row in data["differences"].items()
              if not any(set(pair) <= set(group["versions"]) for group in row["groups"])}
    best = max(scores.values(), default=0)
    return [case for case, score in scores.items() if score == best]
