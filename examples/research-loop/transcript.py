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
        keep = {"dispatch", "result", "checkpoint", "scientist", "extension"}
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
    sent = {d["call"]: d for d in events("dispatch")}
    returns = {d["call"]: d for d in events("result")}
    require(len(sent) == len(returns) == len(calls), "missing event")
    for i, call in enumerate(calls, 1):
        packet, answer = call["packet"], call["result"]
        require(i == call["id"] and call["status"] == "done"
                and sent[i]["job"] == returns[i]["job"] == call["job"]
                and digest(packet) == sent[i]["packet_hash"]
                and digest(answer) == returns[i]["result_hash"]
                and call["receipt"] == returns[i]["receipt"], "call mismatch")
        check_answer(packet, answer)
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
    print(json.dumps(stats, ensure_ascii=False, indent=2))
