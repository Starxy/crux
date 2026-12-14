"""Deterministic comparison schedules and replay. Scores allocate attention only."""

import unicodedata
from collections import Counter

from .config import Ranking
from .models import Pairwise, Winner


def normalized(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def clusters(vertices: list[str], graphs: list[dict]) -> list[list[str]]:
    """Connected overlap hints guide parent diversity. They never delete an idea."""
    groups = {key: {key} for key in vertices}
    for graph in graphs:
        for edge in graph["links"]:
            if edge["relation"] == "overlap":
                group = groups[edge["source"]] | groups[edge["neighbor"]]
                for key in group:
                    groups[key] = group
    return [sorted(groups[key]) for key in vertices if key == min(groups[key])]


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
