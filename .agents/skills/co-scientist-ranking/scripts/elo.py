"""Replay an ordered tournament. No writes, model calls or scheduling."""

import argparse
import json
import sys
from pathlib import Path


START, K = 1200, 24


def adjudicate(ab, ba):
    """Resolve position labels back to the first candidate in the original pair."""
    if "abstain" in (ab, ba):
        return "abstain", None
    if {"A": "B", "B": "A", "tie": "tie"}[ab] != ba:
        return "disputed", None
    if ab == "tie":
        return "draw", 0.5
    return "win", int(ab == "A")


def standings(rows, opponents):
    """Disconnected sets of opponents share no rating evidence."""
    groups, seen = [], set()
    for seed in sorted(rows):
        if seed in seen or not opponents[seed]:
            continue
        group, todo = [], {seed}
        while todo:
            key = todo.pop()
            seen.add(key)
            group.append(rows[key])
            todo.update(opponents[key] - seen)
        groups.append(sorted(group, key=lambda row: (-row["elo"], row["id"])))
    return groups, sorted(set(rows) - seen)


def replay(book):
    rows = {key: {"id": key, "elo": START, "games": 0} for key in book["candidates"]}
    opponents = {key: set() for key in rows}
    results, ids = [], set()
    for match in book["matches"]:
        a, b = match["pair"]
        mid = match["id"]
        if mid in ids:
            raise ValueError(f"duplicate match id {mid}")
        ids.add(mid)
        if b in opponents[a]:
            raise ValueError(f"{mid}: pair {a}, {b} already scored")
        left, right = rows[a], rows[b]
        status, score = adjudicate(match["ab"], match["ba"])
        winner = (a if score == 1 else b) if status == "win" else None
        results.append({"id": mid, "pair": [a, b], "status": status, "winner": winner})
        if score is None:
            continue
        opponents[a].add(b)
        opponents[b].add(a)
        expected = 1 / (1 + 10 ** ((right["elo"] - left["elo"]) / 400))
        delta = K * (score - expected)
        left["elo"] += delta
        right["elo"] -= delta
        left["games"] += 1
        right["games"] += 1

    for row in rows.values():
        row["elo"] = round(row["elo"], 2)
    groups, unrated = standings(rows, opponents)
    n = len(rows)
    coverage = {"scored_pairs": sum(map(len, opponents.values())) // 2,
                "possible_pairs": n * (n - 1) // 2}
    return {"groups": groups, "unrated": unrated, "coverage": coverage, "matches": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tournament", type=Path, help="UTF-8 tournament JSON")
    args = parser.parse_args()
    try:
        book = json.loads(args.tournament.read_text(encoding="utf-8-sig"))
        result = replay(book)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    main()
