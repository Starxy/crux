"""Deterministic views of the model-estimated, goal-specific pairwise graph."""
from .review.contracts import digest

CUTOFF = 80


def edge_id(a, b):
    return "|".join(sorted((a, b)))


def signature(body):
    fields = ("hypothesis", "mechanism", "prediction", "test", "baseline", "falsifier")
    return digest([" ".join(body[k].casefold().split()) for k in fields])


def neighborhoods(ideas, edges, ordered=None, threshold=CUTOFF):
    """Greedy grouping with a minimum similarity to every member, including the anchor."""
    if ordered is None:
        ordered = sorted(ideas, key=lambda k: (
            ideas[k]["status"] != "active", not ideas[k]["games"],
            -(ideas[k]["elo"] or 0), ideas[k]["created"], k))
    groups = []
    for hid in ordered:
        best, target = threshold-1, None
        for group in groups:
            strength = min(edges.get(edge_id(hid, other), {}).get("score",-1) for other in group)
            if strength > best:
                best, target = strength, group
        if target is None:
            groups.append([hid])
        else:
            target.append(hid)
    return groups


def representatives(state, ids=None):
    return [g[0] for g in neighborhoods(state["ideas"],state["edges"],ids)]
