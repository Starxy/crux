"""Self-contained derived files. Verify the external digest before using a snapshot."""

import tempfile
from pathlib import Path

from .files import digest, encode, parse_json

MAX_BYTES = 64 * 1024 * 1024


def manifest_bytes(artifacts: dict[str, bytes]) -> bytes:
    return encode({name: digest(data) for name, data in artifacts.items()})


def publish(directory: Path, artifacts: dict[str, bytes]) -> str:
    if sum(map(len, artifacts.values())) > MAX_BYTES:
        raise ValueError("snapshot exceeds 64 MiB, reduce the batch size")
    manifest = manifest_bytes(artifacts)
    write_new(directory, {**artifacts, "manifest.json": manifest})
    return digest(manifest)


def write_new(directory: Path, files: dict[str, bytes]) -> None:
    """Write a new directory atomically, including editable forms without a manifest."""
    if directory.exists() or directory.is_symlink():
        raise FileExistsError(f"choose a new output directory: {directory}")
    directory.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=directory.parent) as temp:
        stage = Path(temp) / "snapshot"
        stage.mkdir()
        for name, data in files.items():
            if Path(name).name != name or ":" in name:
                raise ValueError("expected simple artifact names")
            (stage / name).write_bytes(data)
        stage.rename(directory)


def load(directory: Path, expected: str | None = None) -> tuple[dict, str]:
    path = directory / "manifest.json"
    if path.is_symlink() or path.stat().st_size > 1_048_576:
        raise ValueError("invalid manifest")
    raw = path.read_bytes()
    fingerprint = digest(raw)
    if expected is not None and fingerprint != expected:
        raise ValueError("unexpected manifest SHA256")
    hashes = parse_json(raw.decode())
    if not isinstance(hashes, dict) or "snapshot.json" not in hashes or len(hashes) > 100:
        raise ValueError("invalid snapshot manifest")
    content = {}
    remaining = MAX_BYTES
    for name, wanted in hashes.items():
        file = directory / name
        if (not name or Path(name).name != name or ":" in name or file.is_symlink()
                or not file.is_file() or file.stat().st_size > remaining):
            raise ValueError(f"invalid artifact: {name}")
        data = file.read_bytes()
        remaining -= len(data)
        if digest(data) != wanted:
            raise ValueError(f"changed artifact: {name}")
        content[name] = data
    return content, fingerprint


def snapshot(content: dict) -> dict:
    data = parse_json(content["snapshot.json"].decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("invalid snapshot")
    return data
