"""UTF-8 input and canonical serialization for reproducible runs."""

import hashlib
import json
from pathlib import Path
from typing import Any

from .models import Inputs, ResearchQuestion

MAX_INPUT = 1_048_576


def local_file(root: Path, name: str) -> Path:
    """Restrict a document named by a screening form to the supplied directory."""
    relative = Path(name)
    if relative.anchor or ".." in relative.parts or ":" in name:
        raise ValueError("document paths must be relative to the document root")
    file = root / relative
    if file.resolve() != file or not file.is_file():
        raise ValueError(f"missing or linked document: {name}")
    return file


def read_bytes(path: Path) -> bytes:
    with path.open("rb") as stream:
        data = stream.read(MAX_INPUT + 1)
    if len(data) > MAX_INPUT:
        raise ValueError(f"input exceeds 1 MiB: {path.name}")
    return data


def read_text(path: Path) -> str:
    return read_bytes(path).decode("utf-8-sig").replace("\r\n", "\n")


def _unique(pairs: list[tuple[str, Any]]) -> dict:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate JSON key")
    return obj


def _invalid(number: str) -> None:
    raise ValueError(f"not a JSON number: {number}")


def parse_json(data: str) -> Any:
    return json.loads(data, object_pairs_hook=_unique, parse_constant=_invalid)


def read_json(path: Path) -> Any:
    return parse_json(read_text(path))


def encode(data: Any) -> bytes:
    return (json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n").encode()


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def load_inputs(goal: Path, project: str, evidence: Path | None, context: Path | None) -> Inputs:
    question = ResearchQuestion(
        project_id=project, statement=read_text(goal),
        scope=[read_text(context)] if context else [],
    )
    return Inputs(question=question, evidence=read_json(evidence) if evidence else [])
