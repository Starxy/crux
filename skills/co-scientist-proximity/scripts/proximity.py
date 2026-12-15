"""Read a hypothesis pool and emit an undirected proximity graph. No network or writes."""

import argparse
from collections import Counter
from itertools import combinations
import json
import math
from pathlib import Path
import sys
import unicodedata

FIELDS = ("mechanism", "prediction", "test")
RELATIONS = ("duplicate", "contrast", "equivalent", "complementary", "unrelated", "uncertain")


def unique_keys(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate JSON key")
    return result


def text(value):
    return isinstance(value, str) and value.strip()


def validate(book):
    if not isinstance(book, dict) or not text(book.get("goal")):
        raise ValueError("provide a nonempty goal")
    if book.keys() - {"goal", "candidates", "vectors", "reviews"}:
        raise ValueError("unknown pool fields")
    pool = book.get("candidates")
    if not isinstance(pool, dict) or not pool:
        raise ValueError("candidates must map version IDs to known fields")
    for key, data in pool.items():
        if not key.strip() or key.strip() != key or not isinstance(data, dict) or not data:
            raise ValueError(f"invalid candidate {key!r}")
        if data.keys() - set(FIELDS) or not all(text(v) for v in data.values()):
            raise ValueError(f"{key}: provide known fields from {FIELDS}, omit unknown ones")

    if "vectors" in book:
        vectors = book["vectors"]
        if not isinstance(vectors, dict) or vectors.keys() != pool.keys():
            raise ValueError("vectors must cover exactly the candidate IDs")
        dimension = None
        for k, v in vectors.items():
            if not (isinstance(v, list) and v and (dimension is None or len(v) == dimension)
                    and all(type(x) in (int, float) and math.isfinite(x) for x in v)
                    and any(v)):
                raise ValueError(f"{k}: need equal-length finite nonzero vectors")
            dimension = len(v)

    reviews = {}
    if not isinstance(book.get("reviews", []), list):
        raise ValueError("reviews must be a list")
    for i, r in enumerate(book.get("reviews", [])):
        if not isinstance(r, dict) or set(r) != {"pair", "score", "relation", "reason"}:
            raise ValueError(f"reviews[{i}]: expected pair, score, relation, reason")
        pair = r["pair"]
        if not (isinstance(pair, list) and len(pair) == 2 and pair[0] != pair[1]
                and all(isinstance(k, str) and k in pool for k in pair)):
            raise ValueError(f"reviews[{i}]: need two different known IDs")
        key = tuple(sorted(pair))
        if key in reviews or type(r["score"]) is not int or not 1 <= r["score"] <= 5:
            raise ValueError(f"reviews[{i}]: duplicate pair or score outside 1-5")
        if r["relation"] not in RELATIONS or not text(r["reason"]):
            raise ValueError(f"reviews[{i}]: expected a reason and one of {RELATIONS}")
        reviews[key] = r
    return reviews


def unit(vector):
    norm = math.hypot(*vector.values())
    return {k: x / norm for k, x in vector.items()} if norm else {}


def embedding(values):
    # Rescale before computing the norm so even tiny or huge finite inputs retain direction.
    scale = max(map(abs, values))
    return unit({i: x / scale for i, x in enumerate(values)})


def cosine(a, b):
    if not a or not b:
        return None
    if len(a) > len(b):
        a, b = b, a
    return round(sum(value * b.get(key, 0) for key, value in a.items()), 6)


def tfidf(texts):
    """Character 2- and 3-grams work without a language-specific tokenizer."""
    counts, df = {}, Counter()
    for key, text in texts.items():
        s = " ".join(unicodedata.normalize("NFKC", text).casefold().split())
        if not s:
            continue
        terms = Counter(s[i:i+n] for n in (2, 3) for i in range(len(s)-n+1))
        counts[key] = terms or Counter([s])
        df.update(counts[key].keys())
    idf = {t: 1 + math.log((1 + len(counts))/(1 + n)) for t, n in df.items()}
    return {k: unit({t: n * idf[t] for t, n in row.items()}) for k, row in counts.items()}


def families(ids, reviews):
    """First fitting group in ID order; a chain of near neighbors is insufficient."""
    close = {pair for pair, r in reviews.items()
             if r["score"] >= 4 and r["relation"] not in ("uncertain", "unrelated")}
    groups = []
    for key in ids:
        for group in groups:
            if all((other, key) in close for other in group):
                group.append(key)
                break
        else:
            groups.append([key])
    return groups


def graph(book):
    reviews = validate(book)
    pool = book["candidates"]
    ids = sorted(pool)
    fields = {f: tfidf({k: item.get(f, "") for k, item in pool.items()}) for f in FIELDS}
    vectors = {k: embedding(v) for k, v in book.get("vectors", {}).items()}
    metric = "embedding" if vectors else "lexical"
    edges = []
    nearest = {i: [] for i in ids}
    best = dict.fromkeys(ids, 0)
    for a, b in combinations(ids, 2):
        scores = {f: cosine(values.get(a), values.get(b)) for f, values in fields.items()}
        known = [s for s in scores.values() if s is not None]
        lexical = round(sum(known) / len(known), 6) if known else None
        edge = {"pair": [a, b], "fields": scores, "lexical": lexical,
                "review": reviews.get((a, b))}
        if vectors:
            edge["embedding"] = cosine(vectors[a], vectors[b])
        edges.append(edge)
        score = edge[metric]
        if score is None or score <= 0:
            continue
        for key, other in ((a, b), (b, a)):
            if score > best[key]:
                best[key] = score
                nearest[key] = [other]
            elif score == best[key]:
                nearest[key].append(other)
    return {"goal": book["goal"], "nodes": ids, "edges": edges,
            "nearest_by": metric, "nearest": nearest, "families": families(ids, reviews)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pool", type=Path, help="UTF-8 pool JSON")
    args = parser.parse_args()
    try:
        data = json.loads(args.pool.read_text(encoding="utf-8-sig"), object_pairs_hook=unique_keys)
        result = graph(data)
    except (OSError, ValueError, OverflowError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    main()
