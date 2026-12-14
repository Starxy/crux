"""Local CLI for creating, running and auditing a bounded study."""
import argparse
import asyncio
import json
from pathlib import Path
import sqlite3
import sys

from . import experiment
from .config import prepare
from .engine import TERMINAL, execute
from .providers import Codex, OpenAI
from .reporting import audit, publish
from .review.contracts import read, require
from .store import Budget, Busy, Store
from .scientist import steer
from .tournament import leaders


def describe(s):
    return {"phase":s["phase"], "stop":s["stop"], "used":s["used"],
            "mode":s["spec"]["mode"], "revisions":len(s.get("notebook", [])),
            "ideas":len(s.get("ideas",{})), "edges":len(s.get("edges",{})),
            "matches":len(s.get("matches",[])), "ranking":leaders(s.get("ideas",{})),
            "feedback":len(s.get("feedback",[])), "provider":s["spec"]["provider"]}


def progress(task, state, error):
    print(f"Task {task} | {error or 'done'} | calls {state['used']['calls']} | "
          f"ideas {len(state['ideas'])} | matches {len(state['matches'])}", file=sys.stderr, flush=True)


def runner(parser):
    parser.add_argument("--steps", type=int, help="graceful pause after N tasks including local actions")
    parser.add_argument("--ask-key", action="store_true", help="prompt privately for a Platform key")
    parser.add_argument("--quiet", action="store_true")


def arguments():
    parser = argparse.ArgumentParser(prog="crux", description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    start = commands.add_parser("start", help="create a new study and start its queue")
    start.add_argument("study", type=Path)
    start.add_argument("--out", required=True, type=Path)
    start.add_argument("--provider", choices=["openai","codex"], required=True)
    start.add_argument("--codex-model")
    start.add_argument("--mode", choices=["team","single"], default="team")
    start.add_argument("--prepare-only", action="store_true", help="validate and create without inference")
    start.add_argument("--allow-search", action="store_true", help="allow configured public Crossref queries")
    runner(start)
    bench = commands.add_parser("benchmark", help="paired multi-budget team and single investigator")
    bench.add_argument("study", type=Path)
    bench.add_argument("--provider", choices=["openai","codex"], required=True)
    bench.add_argument("--calls", required=True, help="increasing ceilings per arm, e.g. 24,48")
    bench.add_argument("--out", required=True, type=Path)
    bench.add_argument("--codex-model")
    bench.add_argument("--prepare-only", action="store_true")
    bench.add_argument("--ask-key", action="store_true")
    bench.add_argument("--quiet", action="store_true")
    commands.add_parser("compare", help="rebuild paired records offline").add_argument("out", type=Path)
    assess = commands.add_parser("assess", help="check and count blinded offline assessments")
    assess.add_argument("out", type=Path)
    assess.add_argument("ballots", type=Path, nargs="+")
    expert = commands.add_parser("steer", help="record a direction, hypothesis, review, or selection")
    expert.add_argument("out", type=Path)
    expert.add_argument("submission", type=Path)
    extend = commands.add_parser("extend", help="raise selected ceilings on a paused standalone study")
    extend.add_argument("out", type=Path)
    extend.add_argument("--note", required=True)
    for unit in ("calls","tokens","seconds","searches"):
        extend.add_argument("--max-"+unit,type=int)
    for action in ["resume","status","audit","resolve","pause","report"]:
        sub = commands.add_parser(action)
        sub.add_argument("out", type=Path)
        if action == "resume":
            runner(sub)
        elif action == "resolve":
            sub.add_argument("key")
            sub.add_argument("decision", choices=["retry","stop"])
            sub.add_argument("--note", required=True)
    return parser


def provider(spec, ask_key):
    timeout = spec["limits"]["timeout"]
    require(spec["provider"] in {"openai","codex"}, "not a live run")
    if spec["provider"] == "codex":
        require(not ask_key, "Codex uses its own sign-in")
        return Codex(spec["codex_model"], timeout)
    return OpenAI.prompt(timeout) if ask_key else OpenAI(timeout=timeout)


def conduct(args):
    root = args.out
    if args.action == "assess":
        return experiment.assess(root, args.ballots)
    if args.action == "compare":
        return experiment.compare(root)
    if args.action == "benchmark":
        points = [int(i) for i in args.calls.split(",")]
        experiment.create(root, read(args.study), args.provider, points, args.codex_model)
        if args.prepare_only:
            return read(root/"protocol.json")
    if (args.action == "benchmark" or
            (args.action in {"resume","status","pause"} and (root/"protocol.json").is_file())):
        if args.action == "status":
            return {arm:describe(Store.snapshot(root/arm)["state"]) for arm in experiment.ARMS}
        if args.action == "pause":
            for arm in experiment.ARMS:
                (root/arm/"PAUSE").touch(exist_ok=True)
            return {"requested":"pause both arms"}
        require(not getattr(args, "steps", None), "use --steps only in a standalone study")
        spec = experiment.specification(root)
        prior = experiment.compare(root)
        if prior["phase"] == "completed" or any(v["outstanding"] for v in prior["arms"].values()):
            return prior
        model = provider(spec, args.ask_key)
        for arm in experiment.ARMS:
            (root/arm/"PAUSE").unlink(missing_ok=True)
        return asyncio.run(experiment.conduct(root, model, progress=None if args.quiet else progress))
    if args.action == "start":
        spec = prepare(read(args.study), provider=args.provider, codex_model=args.codex_model,
                       allow_search=args.allow_search, mode=args.mode)
        Store.create(root, spec)
        if args.prepare_only:
            return describe(Store.snapshot(root)["state"])
    if args.action == "status":
        snapshot = Store.snapshot(root)
        return {**describe(snapshot["state"]), "outstanding": {
            j["key"]:j["status"] for j in snapshot["jobs"]
            if j["status"] in {"queued","running","unknown","failed"}}}
    if args.action == "steer":
        with Store(root) as db:
            row = steer(db, read(args.submission))
            publish(db)
            return {"recorded":row["action"],"interventions":len(db.state["expert"])}
    if args.action == "pause":
        require((root/"crux.sqlite3").is_file(), "not a Crux run")
        (root/"PAUSE").touch(exist_ok=True)
        return {"requested":"pause after in-flight work"}
    if args.action == "extend":
        values = {k:v for k,v in vars(args).items() if k.startswith("max_") and v is not None}
        with Store(root) as db:
            db.extend(values,args.note)
            publish(db)
            return {"limits":db.limits(),"used":db.state["used"]}
    if args.action == "resolve":
        with Store(root) as db:
            db.resolve(args.key, args.decision, args.note)
            return {"unresolved":db.unresolved()}
    if args.action in {"audit","report"}:
        with Store(root) as db:
            result = publish(db) if args.action == "report" else audit(db)
            return {**result, **describe(db.state)}
    with Store(root) as db:
        s = db.state
        if db.unresolved() or s["phase"] in TERMINAL:
            return {**describe(s), "unresolved":db.unresolved()}
        spec = s["spec"]
        if args.action == "resume":
            (root/"PAUSE").unlink(missing_ok=True)
    model = provider(spec, args.ask_key)
    state = asyncio.run(execute(root, model, steps=args.steps, progress=None if args.quiet else progress))
    with Store(root) as db:
        publish(db)
    return describe(state)


def main():
    args = arguments().parse_args()
    try:
        info = conduct(args)
        print(json.dumps(info, ensure_ascii=False, indent=2))
        interrupted = info.get("phase") in {"insufficient","stopped","paused"}
        if args.action in {"resume","start","benchmark"} and interrupted and info.get("stop") not in {
                "step_limit","operator_pause"}:
            return 3
        return 0
    except KeyboardInterrupt:
        print("Interrupted. Check status before resuming.", file=sys.stderr)
        return 130
    except (OSError, ValueError, sqlite3.Error, Budget, Busy) as exc:
        print("crux:", exc, file=sys.stderr)
        return 2
