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


def verify_render(name, prompt, manifest):
    """Check the exact static parts around the filled-in slots in an archived call."""
    if name not in manifest:
        return False
    source = _read(name, manifest[name])
    marker = "Published task\n"
    pos = prompt.find(marker)
    if pos < 0:
        return False
    cursor, last = pos+len(marker), 0
    for match in FIELD.finditer(source):
        part = source[last:match.start()]
        index = prompt.find(part,cursor)
        if index < 0 or (last == 0 and index != cursor):
            return False
        cursor, last = index+len(part), match.end()
    return prompt.find(source[last:]+"\n\nExecution contract\n",cursor) >= 0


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
