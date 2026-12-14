"""Research goal and resource envelope. Model suggestions never alter these ceilings."""
import re
from urllib.parse import urlsplit

from .evidence import LEGACY_NOTE
from .review.contracts import compact, require, string

# Default values are Crux policy. Only the ten-turn ceiling comes from Note 9.
DEFAULTS = {
    "initial": 3, "max_ideas": 6, "max_matches": 12, "max_matches_per_idea": 6,
    "min_games": 1, "top_group": 3, "debate_turns": 5, "meta_every": 4,
    "meta_seconds": 300, "overview_every": 2, "max_calls": 160, "workers": 4,
    "max_tokens": 1500000, "max_seconds": 1800, "timeout": 120, "max_searches": 8,
    "max_assumptions": 3, "max_observations": 2, "max_sources": 5,
    "max_invalid_matches": 3, "max_epochs": 12, "max_task_attempts": 3,
}
UPPER = {"workers": 16, "max_assumptions": 12, "max_ideas": 1000, "max_sources": 30,
         "max_observations": 10, "debate_turns": 10, "timeout": 3600}
METHODS = ("grounding", "feasibility", "inspiration", "combine", "simplify", "out_of_box")
INITIAL = ("literature", "debate", "assumptions")


def no_secrets(data):
    require(not re.search(r"sk-(?:proj-|svcacct-)?[a-zA-Z0-9_-]{36,}|Bearer\s+\S{12,}", compact(data)),
            "possible credential in research materials")


def prepare(data, *, provider="openai", allow_search=False, codex_model=None, mode="team"):
    require(isinstance(data, dict), "expected a JSON object")
    no_secrets(data)
    allowed = {"goal", "criteria", "constraints", "domain", "sources", "search", "limits",
               "novelty_required", "swap_top", "evolution", "initial_methods", "language",
               "seed", "ideas", "semantic_neighbors", "weights", "safety"}
    require(not set(data) - allowed, "unsupported research field")
    require(provider in {"openai", "codex", "fixture"}, "unknown model transport")
    require(mode in {"team", "single"}, "unknown operating mode")
    require(not codex_model or (provider == "codex" and
            re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,100}", codex_model)), "invalid model")
    spec = {"provider": provider, "mode": mode, "codex_model": codex_model}
    for k, default in (("goal", ""), ("domain", "general research"), ("language", "English"),
                       ("safety", "Use only the authorized sources. Propose no unsafe or unethical work.")):
        value = string(data.get(k, default), k)
        require(len(value) <= 6000, f"{k} too long")
        spec[k] = value
    for k, default in (("novelty_required", False), ("swap_top", True), ("semantic_neighbors", True)):
        value = data.get(k, default)
        require(type(value) is bool, f"{k} must be boolean")
        spec[k] = value
    spec["seed"] = data.get("seed", 42)
    require(type(spec["seed"]) is int, "expected integer seed")
    for k, default in (("criteria", ["correctness", "novelty", "testability", "feasibility"]),
                       ("constraints", []), ("ideas", []), ("initial_methods", list(INITIAL)),
                       ("evolution", list(METHODS))):
        attr = data.get(k, default)
        require(isinstance(attr, list) and all(string(t, k) and len(t) <= 6000 for t in attr)
                and len(set(attr)) == len(attr), f"invalid {k}")
        if k not in {"constraints", "ideas"}:
            require(attr, f"empty {k}")
        spec[k] = list(attr)
    require(set(spec["initial_methods"]) <= set(INITIAL), "invalid generation method")
    require(set(spec["evolution"]) <= set(METHODS), "invalid evolution method")
    spec["limits"] = dict(DEFAULTS)
    if provider == "codex":
        spec["limits"].update(max_tokens=6000000, workers=2)
    limits = data.get("limits", {})
    require(isinstance(limits, dict) and limits.keys() <= DEFAULTS.keys(), "invalid resource limits")
    for key, v in limits.items():
        minimum = {"max_searches": 0, "debate_turns": 3, "max_ideas": 2}.get(key, 1)
        require(type(v) is int and minimum <= v <= UPPER.get(key, 10**10), f"invalid limit: {key}")
        spec["limits"][key] = v
    lim = spec["limits"]
    require(mode != "single" or lim["max_calls"] >= 2, "single run needs a plan and at least one draft")
    require(lim["initial"] + len(spec["ideas"]) <= lim["max_ideas"], "initial pool exceeds max_ideas")
    require(lim["min_games"] <= lim["max_matches_per_idea"], "inconsistent coverage goal")
    require(lim["top_group"] >= 2, "top_group requires at least two slots")
    factors = data.get("weights", {})
    roles = {"generation", "reflection", "ranking", "proximity", "evolution", "meta", "supervisor"}
    require(isinstance(factors, dict) and set(factors) <= roles
            and all(type(x) in (int, float) and .1 <= x <= 10 for x in factors.values()),
            "role weights must be between 0.1 and 10")
    spec["weights"] = factors.copy()
    search = data.get("search", "local")
    require(search in ("local", "crossref") and (search == "local" or allow_search),
            "Crossref sends public queries, use --allow-search")
    spec["search"] = search
    sources = data.get("sources", [])
    require(isinstance(sources, list), "invalid source list")
    seen = set()
    for item in sources:
        keys = {"id", "title", "url", "locator", "text", "access"}
        require(isinstance(item, dict) and keys <= item.keys() <= keys | {"authors", "year", "commentary"},
                "invalid source fields")
        require(all(string(item[k], k) for k in keys), "invalid source")
        require(re.fullmatch(r"[A-Za-z][A-Za-z0-9._-]{0,49}", item["id"])
                and item["id"] not in seen, "missing or duplicate source ID")
        seen.add(item["id"])
        require(item["access"] in {"abstract", "full_text", "excerpt", "provided"}, "invalid access")
        require(len(item["text"]) <= 250000, "source too large")
        require(LEGACY_NOTE not in item["text"], "move curator notes to commentary")
        if "commentary" in item:
            require(len(string(item["commentary"], "commentary")) <= 3000, "note too long")
        u = urlsplit(item["url"])
        require((u.scheme in {"https", "http"} and u.hostname and u.username is None)
                or item["url"].startswith("local:"), "invalid reference, use https: or local:")
        if "authors" in item:
            require(isinstance(item["authors"], list) and all(string(a, "author") for a in item["authors"]),
                    "invalid authors")
        if "year" in item:
            require(type(item["year"]) is int, "invalid year")
    spec["sources"] = [dict(s) for s in sources]
    return spec
