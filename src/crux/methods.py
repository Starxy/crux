"""Versioned instructions from this distribution only. No discovery or code execution."""

import re
from importlib.resources import files

from .adapters.base import Request
from .files import digest

ROUTES = {
    "review": "review", "generate": "hypothesize", "baseline": "hypothesize",
    "pairwise": "compare", "evolve": "revise",
    "meta": "meta-review",
    "plan": "plan", "overview": "overview",
    "proximity": "proximity", "challenge": "debate", "reply": "debate",
}
LITERATURE = ("literature", "evidence")
NAMES = tuple(sorted({"crux-" + name for name in (*ROUTES.values(), *LITERATURE)}))
FRONT = re.compile(
    r'---\nname: ([a-z0-9-]+)\ndescription: ([^\n]+)\nmetadata:\n  version: "(\d+\.\d+\.\d+)"\n---\n'
)


def read_skill(name: str) -> tuple[dict[str, str], str]:
    if name not in NAMES:
        raise ValueError("unknown built-in skill")
    text = files("crux").joinpath("skills", name, "SKILL.md").read_text(encoding="utf-8")
    header = FRONT.match(text)
    if not header or name != header[1] or not text[header.end():].strip():
        raise ValueError(f"invalid skill file: {name}")
    return {"name": name, "description": header[2], "version": header[3],
            "sha256": digest(text.encode())}, text


def versions() -> dict[str, str]:
    return {s["name"]: s["version"] + "@" + s["sha256"] for s, _ in map(read_skill, NAMES)}


def guided(request: Request, snapshot: dict[str, str]) -> Request:
    name = "crux-" + ROUTES[request.kind]
    meta, text = read_skill(name)
    if snapshot.get(name) != meta["version"] + "@" + meta["sha256"]:
        raise ValueError(f"skill version changed: {name}")
    instructions = text[FRONT.match(text).end():].strip() + "\n\n本次任务以如下范围与输出契约为准。\n"
    return request.model_copy(update={"instructions": instructions + request.instructions})
