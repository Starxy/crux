"""Run two deterministic workload shapes against a synthetic peer. No model or network."""
import argparse
import asyncio
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/"tests")]

from crux.config import METHODS, prepare
from crux.engine import execute
from crux.reporting import publish
from crux.review.contracts import require, write
from crux.store import Store
from test_loop import ScriptedPeer
from test_science import DOC


class Peer(ScriptedPeer):
    def respond(self, call):
        answer = super().respond(call)
        if call.name == "strategy" and "evolve" in call.schema["properties"]["action"]["enum"]:
            answer.update(action="evolve")
        return answer


def run(root, size, depth):
    initial, extra = (2, len(METHODS)+1) if depth else (size, 3)
    count = initial+extra
    settings = {"goal":"Synthetic scheduling check only", "sources":[DOC],
                "limits":{"debate_turns":3, "workers":8, "initial":initial,
                          "max_ideas":count,"max_epochs":count, "max_matches":initial+extra*3,
                          "max_calls":max(650,40*count), "max_tokens":2000000, "max_seconds":1800,
                          "max_matches_per_idea":12,"max_assumptions":1,"max_observations":1,
                          "meta_every":6,"max_searches":0}}
    Store.create(root,prepare(settings,provider="fixture"))
    model = Peer()
    start = time.monotonic()
    s = asyncio.run(execute(root,model))
    with Store(root) as db:
        result = publish(db)
    require(s["phase"]=="completed" and not result["never_played"], "incomplete synthetic run")
    require(len(s["ideas"])==count and result["edges"]==count*(count-1)//2,
            "missing hypotheses or pairs")
    require(1 < model.peak <= settings["limits"]["workers"], "lost concurrency bound")
    methods = sorted({i["method"] for i in s["ideas"].values()})
    if depth:
        require(set(METHODS) <= set(methods), "unexercised evolution branch")
    else:
        require(len(s["overviews"][-1]["ids"]) == min(10,count), "wrong overview size")
    summary = {"workload":"deep" if depth else "wide", "synthetic":True,
               "methods":methods, "submitted":count, "peak":model.peak, "edges":result["edges"],
               "calls":result["calls"], "scored":result["scored"], "meta_parts":result["actions"]["meta"],
               "feedback":len(s["feedback"]), "finalists":len(s["overviews"][-1]["ids"]),
               "never_played":result["never_played"], "time":round(time.monotonic()-start,2)}
    print(json.dumps(summary),flush=True)
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path)
    parser.add_argument("--size",type=int,default=24)
    args = parser.parse_args()
    require(6 <= args.size <= 64, "choose a synthetic cohort from 6 to 64")
    args.output.mkdir(parents=True, exist_ok=False)
    runs = [run(args.output/key,args.size,key=="deep") for key in ("deep","wide")]
    write(args.output/"workloads.json",runs)
