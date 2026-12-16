"""Replay supplied and recorded replies in a temporary study. No model or instrument calls."""
from fractions import Fraction
import gzip
from pathlib import Path
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "skills/co-scientist/scripts"))
from ledger import create, decode, digest, encode, require, transaction
from protocol import check_answer
from report import audit
from supervisor import Supervisor

PREFIX = "90c00b518fc319c0e3c8186789ad594559354642199fb04d4c361ed7742eb3b8"
RECORD = "bd98635ff6485829722682417c5713fd59ac2460fb0fd02ada0a38a28dd83c74"
COSTS = {1: 1, 2: 1, 3: 3, 4: 5}


def feasible(error, budget):
    """Closed intervals touching at a single result are still ambiguous."""
    return [f"P{x}" for x, cost in COSTS.items() if cost <= budget and abs(x*x - 2*x) > 2*error]


def verify():
    calls = decode(gzip.decompress((HERE / "calls.json.gz").read_bytes()))
    require(digest(calls[:11]) == PREFIX and digest(calls) == RECORD, "record changed")
    host, live = calls[:11], calls[11:]
    require(all(row["receipt"]["provider"] == "host" and row["receipt"]["context"] == "fixture"
                for row in host), "unexpected preparation")
    require([row["packet"]["action"] for row in live] == ["decide", "overview"]
            and all(row["receipt"]["provider"] == "codex" for row in live)
            and len({row["receipt"]["context"] for row in live}) == 2, "unexpected CLI receipts")
    study = calls[0]["packet"]["inputs"]["study"]
    require(study["cases"] == {f"P{x}": f"x={x}，一次成本 {cost}" for x, cost in COSTS.items()},
            "test conditions changed")
    for i, rule in enumerate((lambda x: x*x, lambda x: 2*x), 1):
        row = calls[i]
        require(row["packet"]["action"] == "generate" and
                row["result"]["forecasts"] == [dict(case_id=f"P{x}", value=str(rule(x))) for x in COSTS],
                "supplied forecasts changed")
    flow = Supervisor()
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "replay"
        create(path, dict(study=study, workers=1, mode="team", limit=14, points=[11, 14], skills=flow.skills))
        for row in calls:
            packet, result = row["packet"], row["result"]
            check_answer(packet, result)
            with transaction(path) as tx:
                task = tx.claim(flow, "replay")
                require(task and task["call"] == row["id"] and task["packet"]["action"] == packet["action"],
                        "dispatch order changed")
                if row["id"] > len(host):
                    inputs = task["packet"]["inputs"]
                    require(inputs["predictions"] == packet["inputs"]["predictions"], "comparison changed")
                    if packet["action"] == "decide":
                        require(inputs["predecision"] == packet["inputs"]["predecision"], "advice changed")
                # Only the offline simulation fills in later protocol fields.
                adapted = {"safety": "clear", **result}
                if packet["action"] == "plan":
                    adapted.setdefault("task_type", "analysis")
                tx.complete(flow, task["ticket"], adapted, dict(provider="replay"))
        with transaction(path, write=False) as tx:
            snap = tx.snapshot()
    info = audit(snap)
    require(info["allocation"]["overrides"] == 1 and snap["status"]["status"] == "complete"
            and not snap["status"]["pending"] and not info["revisions"][-1]["standings"]["groups"],
            "unexpected result")
    inputs = live[0]["packet"]["inputs"]
    return dict(entries=dict(controlled=len(host), codex=len(live),
                             reported_tokens=sum(row["receipt"]["tokens"] for row in live)),
                point_separation=inputs["predictions"]["most_separating"],
                suggested=inputs["predecision"]["suggested"], choice=live[0]["result"]["choice"],
                guaranteed=feasible(Fraction(3, 5), 3), conclusion=live[1]["result"]["conclusion"],
                revision_rule=live[1]["result"]["change_if"])


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print(encode(verify()))
