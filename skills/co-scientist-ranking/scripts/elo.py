"""Replay an ordered tournament. No writes, model calls or scheduling."""

import argparse
import json
import sys
from pathlib import Path


START, K = 1200, 24


def unique_keys(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"duplicate JSON key {key!r}")
        obj[key] = value
    return obj


def require_text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be non-empty text")


def require_keys(value, keys, where):
    if not isinstance(value, dict):
        raise ValueError(f"{where} must be an object")
    difference = value.keys() ^ keys
    if difference:
        raise ValueError(f"{where}: missing or unexpected fields: {', '.join(sorted(difference))}")


def check_book(book):
    require_keys(book, {"question", "criterion", "candidates", "matches"}, "tournament")
    for key in ("question", "criterion"):
        require_text(book[key], key)
    candidates = book["candidates"]
    if not isinstance(candidates, dict) or not candidates:
        raise ValueError("candidates must map version IDs to descriptions")
    for key, description in candidates.items():
        if not key or key.strip() != key:
            raise ValueError("candidate ID must not be blank or padded")
        require_text(description, f"candidates.{key}")
    if not isinstance(book["matches"], list):
        raise ValueError("matches must be an ordered array")


def check_match(match, candidates, position):
    where = f"matches[{position}]"
    require_keys(match, {"id", "pair", "ab", "ba", "judge", "reason"}, where)
    for key in ("id", "judge", "reason"):
        require_text(match.get(key), f"{where}.{key}")
    pair = match.get("pair")
    if not (isinstance(pair, list) and len(pair) == 2 and pair[0] != pair[1]
            and all(isinstance(key, str) and key in candidates for key in pair)):
        raise ValueError(f"{where}.pair needs two different candidate IDs from candidates")
    for key in ("ab", "ba"):
        if match.get(key) not in ("A", "B", "tie", "abstain"):
            raise ValueError(f"{where}.{key} must be A, B, tie or abstain")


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
    check_book(book)
    rows = {key: {"id": key, "elo": START, "games": 0} for key in book["candidates"]}
    opponents = {key: set() for key in rows}
    results, ids = [], set()
    for i, match in enumerate(book["matches"]):
        check_match(match, rows, i)
        a, b = match["pair"]
        mid = match["id"]
        if mid in ids:
            raise ValueError(f"duplicate match id {mid}")
        ids.add(mid)
        if b in opponents[a]:
            raise ValueError(f"{mid}: pair {a}, {b} already scored")
        left, right = rows[a], rows[b]
        status, score = adjudicate(match["ab"], match["ba"])
        result = {"id": mid, "pair": [a, b], "status": status, "winner": None, "delta_first": 0}
        results.append(result)
        if status == "win":
            result["winner"] = a if score == 1 else b
        if score is None:
            continue
        opponents[a].add(b)
        opponents[b].add(a)
        expected = 1 / (1 + 10 ** ((right["elo"] - left["elo"]) / 400))
        delta = K * (score - expected)
        result["delta_first"] = round(delta, 2)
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
    return {"question": book["question"], "criterion": book["criterion"],
            "groups": groups, "unrated": unrated, "coverage": coverage, "matches": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tournament", type=Path, help="UTF-8 tournament JSON")
    args = parser.parse_args()
    try:
        book = json.loads(args.tournament.read_text(encoding="utf-8-sig"),
                          object_pairs_hook=unique_keys)
        result = replay(book)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    main()
