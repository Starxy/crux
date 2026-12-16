"""Check the synthetic retrieval intervention directly against the retained worker packets."""
import argparse
from collections import Counter
import gzip
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "skills" / "co-scientist" / "scripts"))
from ledger import decode, digest, encode, require, transaction
from protocol import check_answer
from report import audit


def snapshot(path):
    with transaction(path, write=False) as tx:
        return tx.snapshot()


def extract(before, after):
    """Original ledgers stay private. Omit host settings, paths, tickets and database files."""
    for run in (before, after):
        require(run["status"]["status"] in ("complete", "insufficient")
                and run["status"]["usage"]["active"] == 0, "study not settled")
        audit(run)
    require(before["state"]["revision"] == 1 and after["state"]["revision"] == 2,
            "expected the original and one revised study")
    old = before["state"]["research"]
    require(old == after["state"]["history"][0]["research"], "previous research replaced")
    for key in ("jobs", "events", "calls", "samples"):
        require(before[key] == after[key][:len(before[key])], f"old {key} changed")

    def events(run):
        keep = {"dispatch", "result", "checkpoint", "scientist", "extension", "retry_authorized"}
        return [row for row in run["events"] if row["kind"] in keep]

    data = dict(calls=after["calls"], samples=after["samples"], events=events(after))
    original = dict(calls=before["calls"], samples=before["samples"], events=events(before))
    prefix = {key: dict(count=len(rows), sha256=digest(rows)) for key, rows in original.items()}
    return dict(prefix=prefix, records=data, checksum=digest(data))


def check(trace):
    data = trace["records"]
    require(digest(data) == trace["checksum"], "record changed")
    for key, metadata in trace["prefix"].items():
        require(digest(data[key][:metadata["count"]]) == metadata["sha256"], f"old {key} changed")
    cut = trace["prefix"]["calls"]["count"]
    calls, samples = data["calls"], data["samples"]
    require(0 < cut < len(calls), "missing follow-up")
    question = (HERE / "question.txt").read_text(encoding="utf-8-sig").strip()
    change = decode((HERE / "update.json").read_text(encoding="utf-8-sig"))
    original = (HERE / "汇总.md").read_text(encoding="utf-8-sig").strip()
    require(calls[0]["packet"]["inputs"]["study"]["goal"] == question, "wrong initial question")
    require(calls[cut]["packet"]["inputs"]["study"]["goal"] == change["goal"], "wrong revision")

    def events(kind):
        return [row["data"] for row in data["events"] if row["kind"] == kind]

    require([row["update"] for row in events("scientist")] == [change], "changed intervention")
    def indexed(kind):
        rows = {row["data"]["call"]: row for row in data["events"] if row["kind"] == kind}
        require(len(rows) == len(events(kind)) == len(calls)
                and set(rows) == set(range(1, len(calls) + 1)), "missing or repeated call event")
        return rows

    ids = [row["id"] for row in data["events"]]
    require(ids == sorted(set(ids)), "unexpected event order")
    sent, returns = indexed("dispatch"), indexed("result")
    changed_at = next(row["id"] for row in data["events"] if row["kind"] == "scientist")
    require(max(returns[i]["id"] for i in range(1, cut + 1)) < changed_at < sent[cut + 1]["id"],
            "intervention out of sequence")
    for i, call in enumerate(calls, 1):
        packet, answer = call["packet"], call["result"]
        dispatch, result = sent[i]["data"], returns[i]["data"]
        require(i == call["id"] and call["status"] == result["status"]
                and sent[i]["id"] < returns[i]["id"]
                and dispatch["job"] == result["job"] == call["job"]
                and digest(packet) == dispatch["packet_hash"]
                and digest(answer) == result["result_hash"]
                and call["receipt"] == result["receipt"], "call mismatch")
        if call["status"] == "done":
            check_answer(packet, answer)
        else:
            require(call["status"] == "failed" and call["error"] == result["error"],
                    "unexpected call status")
            try:
                check_answer(packet, answer)
            except ValueError:
                pass
            else:
                raise ValueError("expected rejected output")
            later = next((c for c in calls[i:] if c["job"] == call["job"]), None)
            require(later and later["status"] == "done" and any(
                row["kind"] == "retry_authorized" and row["data"]["job"] == call["job"]
                and row["data"]["reason"].strip() and returns[i]["id"] < row["id"] < sent[later["id"]]["id"]
                for row in data["events"]), "rejected answer lacks an authorized later result")
        materials = packet["inputs"]["study"]["sources"]
        require(original in {text.strip().replace("\r\n", "\n") for text in materials.values()},
                "wrong initial material")
        for key, value in change["sources"].items():
            require(key not in materials if i <= cut else materials.get(key) == value, "evidence timing")
    samples_at = {row["calls"]: row["sha256"] for row in events("checkpoint")}
    require(len(samples_at) == len(samples), "missing sample")
    for item in samples:
        require(samples_at[item["usage"]["calls"]] == digest(item), "checkpoint changed")
    require({cut, len(calls)} <= set(samples_at), "missing final sample")
    require(any(change["review"].items() <= row.items() for call in calls[cut:]
                for row in call["packet"]["inputs"].get("scientist_reviews", [])), "review missing")
    require(not calls[cut]["packet"]["inputs"].get("standings"), "old rankings exposed")

    rows = []
    for phase, part in enumerate((calls[:cut], calls[cut:]), 1):
        contexts, tools, failures, actions = set(), Counter(), Counter(), Counter()
        for call in part:
            receipt = call["receipt"]
            require(receipt["provider"] == "codex", "unexpected provider")
            contexts.add(receipt["context"])
            tools.update(receipt["tools"])
            failures.update(receipt["tool_failures"])
            actions[call["packet"]["action"]] += 1
        last = part[-1]
        require(last["packet"]["action"] == "overview", "missing overview")
        final = next(s for s in samples if s["usage"]["calls"] == last["id"])
        require(final["revision"] == phase, "wrong checkpoint version")
        rows.append(dict(revision=phase, calls=len(part), contexts=len(contexts),
                         failed=[c["id"] for c in part if c["status"] != "done"],
                         tokens=sum(c["receipt"]["tokens"] for c in part),
                         cached=sum(c["receipt"]["cached_input_tokens"] for c in part),
                         actions=actions, tools=tools, tool_failures=failures, eligible=final["eligible"],
                         reviews={k: [r["result"]["verdict"] for r in v] for k, v in final["reviews"].items()},
                         conclusion=last["result"]["conclusion"]))
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--build", type=Path, nargs=2, metavar=("FIRST", "CONTINUED"))
    parser.add_argument("--archive", type=Path, default=HERE / "retrieval.json.gz")
    args = parser.parse_args()
    if args.build:
        data = extract(*(snapshot(p) for p in args.build))
        check(data)
        with args.archive.open("xb") as f:
            with gzip.GzipFile(filename="", mode="wb", fileobj=f, mtime=0) as out:
                out.write(encode(data).encode())
    with gzip.open(args.archive, "rb") as f:
        stats = check(decode(f.read()))
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(stats, ensure_ascii=False, indent=2))
