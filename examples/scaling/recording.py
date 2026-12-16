"""Create and read portable, ticket-free snapshots for the sealed matrix. This never runs a worker."""
import argparse
import gzip
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import matrix
from ledger import decode, digest, encode, require

FORMAT = "crux-scaling/1"


def source(root):
    """Both backends deliver the same snapshots to the original verifier and scoring rules."""
    if root.is_dir():
        plan = matrix.read(root / "manifest.json")
        require("source_manifest" not in plan, "historical trials require the pinned archive")
        return plan, lambda label: matrix.snapshot(root / label)
    with gzip.open(root, "rb") as stream:
        data = decode(stream.read())
    plan, runs = data["plan"], data["runs"]
    require(data["format"] == FORMAT and data["checksum"] == digest(runs)
            and set(runs) == set(plan["schedule"]), "damaged or incomplete archive")
    if "source_manifest" in plan:
        # Historical snapshots carry their original manifest digest and event chain.
        pinned = matrix.read(matrix.HERE / "lock.json")["recorded"]
        require(data["checksum"] == pinned["runs"], "changed historical record")
    return plan, runs.__getitem__


def trials(design, plan, load):
    lock = matrix.read(matrix.HERE / "lock.json")
    scheduled = {matrix.label(t): t for t in matrix.schedule(design)}
    if "source_manifest" in plan:
        require(digest(plan) == lock["recorded"]["plan"] and set(plan["schedule"]) == set(scheduled),
                "wrong historical manifest")
    else:
        require(plan["lock"] == lock and plan["schedule"] == list(scheduled)
                and plan["provider"] in ("codex", "fixture"), "wrong manifest")
    for label in plan["schedule"]:
        trial = scheduled[label]
        snap = load(label)
        matrix.verify(snap, trial, design, plan, source_manifest=plan.get("source_manifest"))
        state = snap["state"]
        require(state["config"]["project"] == "isolated-per-task"
                and not any("ticket" in c for c in snap["calls"]), "unexpected project or ticket")
        require(not any(c["status"] == "running" for c in snap["calls"]), "unsettled trial")
        require(len({c["job"] for c in snap["calls"]}) == len(snap["calls"]), "unexpected retry")
        failed = any(c["status"] in {"failed", "unknown"} for c in snap["calls"])
        status = "needs_resolution" if failed else state["phase"]
        if status == "running" and state["issued"] == state["limit"]:
            status = "limit"
        require(snap["status"]["status"] == status, "changed outcome status")
        yield trial, snap


def save(root, path):
    """Keep every scheduled result, including unresolved ones. Archive only public teaching materials."""
    if path.exists():
        raise FileExistsError(path)
    plan, load = source(root)
    design = matrix.locked()
    runs = {matrix.label(t): snap for t, snap in trials(design, plan, load)}
    data = dict(format=FORMAT, plan=plan, checksum=digest(runs), runs=runs)
    with path.open("xb") as output:
        with gzip.GzipFile(filename="", mode="wb", fileobj=output, mtime=0) as compressed:
            compressed.write((encode(data) + "\n").encode("utf-8"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("folder", type=Path)
    parser.add_argument("new_archive", type=Path)
    args = parser.parse_args()
    save(args.folder, args.new_archive)
