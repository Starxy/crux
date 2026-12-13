"""Versioned instructions from this distribution only. No discovery or code execution."""

import re
from importlib.resources import files
from pathlib import Path

from .adapters.base import Request
from .files import digest

ROUTES = {
    "review": "review", "generate": "hypothesize", "baseline": "hypothesize",
    "pairwise": "compare", "evolve": "revise",
    "meta": "meta-review",
    "proximity": "proximity", "challenge": "debate", "reply": "debate",
}
STANDALONE = ("literature", "evidence", "gap", "cpu-plan", "manuscript", "peer-review", "respond")
NAMES = tuple(sorted({"crux-" + name for name in (*ROUTES.values(), *STANDALONE)}))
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


def guided(request: Request, snapshot: dict[str, str] | None) -> Request:
    if snapshot is None:
        return request
    name = "crux-" + ROUTES[request.kind]
    meta, text = read_skill(name)
    if snapshot.get(name) != meta["version"] + "@" + meta["sha256"]:
        raise ValueError(f"skill version changed: {name}")
    instructions = text[FRONT.match(text).end():].strip() + "\n\n本次任务以如下范围与输出契约为准。\n"
    return request.model_copy(update={"instructions": instructions + request.instructions})


def export(directory: Path, names: list[str]) -> None:
    items = {name: read_skill(name)[1] for name in names or NAMES}
    directory.mkdir(parents=True, exist_ok=False)
    for name, text in items.items():
        folder = directory / name
        folder.mkdir()
        (folder / "SKILL.md").write_text(text, encoding="utf-8", newline="\n")
