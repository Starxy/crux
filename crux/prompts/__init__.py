"""Published text is immutable. Runtime envelopes are built outside this module."""
import hashlib
import json
import re
from pathlib import Path

PAPER = Path(__file__).parent / "paper"
# Note 9.2 includes a literal unmatched '{'. Avoid format() and nested interpolation.
FIELD = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_ ]*)\}|\[(ResearchGoal|Hypothesis[123])\]")


def _read(name, record):
    data = (PAPER / f"{name}.txt").read_bytes()
    if hashlib.sha256(data).hexdigest() != record["sha256"]:
        raise ValueError(f"Published prompt changed: {name}")
    return data.decode("utf-8")


def catalog():
    manifest = json.loads((PAPER / "manifest.json").read_bytes())
    for name, record in manifest.items():
        _read(name, record)
    return manifest


def render(name, **fields):
    manifest = json.loads((PAPER / "manifest.json").read_bytes())
    if name not in manifest:
        raise ValueError(f"Unknown paper prompt: {name}")

    def replace(match):
        key = match[1] or match[2]
        if key not in fields:
            raise ValueError(f"{name} requires {key!r}")
        return fields[key]

    return FIELD.sub(replace, _read(name, manifest[name]))
