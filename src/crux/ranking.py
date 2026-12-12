"""Deterministic comparison schedules and replay. Scores allocate attention only."""

import itertools
import math
import random
import re
import unicodedata
from collections import Counter

from .config import Ranking
from .models import Pairwise, Winner


def normalized(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def similarities(pool: list[dict], idea: dict) -> tuple[str | None, list[str]]:
    """Only identical claims AND mechanisms are skipped. Other overlaps are hints."""
    def key(item):
        return normalized(item["statement"]), normalized(item["mechanism"])

    def grams(text):
        return {text[i:i + 3] for i in range(len(text) - 2)}

    related = []
    signature = key(idea)
    terms = grams(" ".join(signature))
    for other in pool:
        other_key = key(other)
        if other_key == signature:
            return other["id"], related
        overlap = grams(" ".join(other_key))
        if signature[1] == other_key[1] or len(terms & overlap) >= 0.65 * max(1, len(terms | overlap)):
            related.append(other["id"])
    return None, related


def neighbors(ideas: list[dict]) -> list[list[str]]:
    """Mutual nearest texts within one generation. A hint, never a merge."""
    vectors = {}
    frequency = Counter()
    for idea in ideas:
        text = normalized(idea["statement"] + " " + idea["mechanism"])
        words = set(re.findall(r"[a-z]{3,}", text))
        words.update(re.findall(r"(?=([\u3400-\u9fff]{2}))", text))
        vectors[idea["id"]] = words
        frequency.update(words)
    # Reduce the influence of phrases repeated across the whole research goal.
    weights = {
        token: (1 + math.log((1 + len(ideas)) / (1 + count))) ** 2
        for token, count in frequency.items()
    }
    norms = {key: math.sqrt(math.fsum(weights[t] for t in words)) for key, words in vectors.items()}
    best = {}
    for a, b in itertools.combinations(vectors, 2):
        shared = vectors[a] & vectors[b]
        if len(shared) < 3:
            continue
        score = math.fsum(weights[t] for t in shared) / (norms[a] * norms[b])
        for source, target in ((a, b), (b, a)):
            if source not in best or score > best[source][0]:
                best[source] = (score, target)
    return [[a, b] for a, (_, b) in best.items() if a < b and best[b][1] == a]


def update(a: float, b: float, winner: Winner, k: int = 24) -> tuple[float, float]:
    if winner == "abstain":
        return a, b
    score = {"a": 1, "tie": 0.5, "b": 0}[winner]
    delta = k * (score - 1 / (1 + 10 ** ((b - a) / 400)))
    return a + delta, b - delta


class Match(Pairwise):
    id: str
    round: int


def replay(ids: list[str], matches: list[dict], config: Ranking) -> dict:
    scores = dict.fromkeys(ids, float(config.initial_elo))
    seen = {}
    played, abstained = Counter(), Counter()
    choices: dict[tuple[str, str], set[str]] = {}
    for data in matches:
        match = Match.model_validate(data)
        if match.id in seen:
            if seen[match.id] != match:
                raise ValueError(f"conflicting match: {match.id}")
            continue
        seen[match.id] = match
        a, b = match.candidate_a, match.candidate_b
        if a == b or a not in scores or b not in scores:
            raise ValueError("ineligible pair")
        if match.winner == "abstain":
            abstained.update([a, b])
            continue
        victor = {"a": a, "b": b, "tie": "tie"}[match.winner]
        choices.setdefault((min(a, b), max(a, b)), set()).add(victor)
        played.update([a, b])
        scores[a], scores[b] = update(scores[a], scores[b], match.winner, config.k_factor)
    return {
        "standings": [
            {"id": key, "elo": round(scores[key], 4), "played": played[key], "abstained": abstained[key]}
            for key in sorted(scores, key=lambda key: (-scores[key], -played[key], key))
        ],
        "pairs_judged": len(choices), "pairs_possible": len(ids) * (len(ids) - 1) // 2,
        "disagreements": [list(pair) for pair, values in choices.items() if len(values) > 1],
    }


def schedule(ids: list[str], fresh: set[str], limit: int, config: Ranking, round_no: int):
    """Prefer uncovered candidates. Swap the first pair if budget allows."""
    rng = random.Random(config.seed + round_no)
    pool = list(ids)
    if config.shuffle_positions:
        rng.shuffle(pool)
    pairs = [(a, b) for a, b in itertools.combinations(pool, 2) if a in fresh or b in fresh]
    if not pairs or limit <= 0:
        return []
    result = []
    covered = set()
    for a, b in pairs:
        if a in covered or b in covered:
            continue
        result.append((a, b))
        covered.update([a, b])
    first = result[0]
    result.append((first[1], first[0]))
    scheduled = set(result)
    result.extend(pair for pair in pairs if pair not in scheduled)
    return result[:limit]
