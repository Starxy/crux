"""Run a research study in its own directory. No model calls without explicit --codex."""
import argparse
import asyncio
import os
import re
import sqlite3
import sys
from pathlib import Path

if __name__ == "__main__":
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from codex_worker import Codex
from dispatcher import drive
from ledger import create, decode, digest, encode, require, transaction
from library import intake
from memory import recall
from protocol import engine_hash, prompt
from report import report, audit
from supervisor import check_study, Single, Supervisor


def read(path):
    text = sys.stdin.read() if path == "-" else Path(path).read_text(encoding="utf-8-sig")
    return decode(text)


def output(value, target=None):
    body = value if isinstance(value, str) else encode(value)
    if target:
        with Path(target).open("x", encoding="utf-8", newline="\n") as out:
            out.write(body.rstrip() + "\n")
    else:
        print(body, flush=True)


def parse():
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    sub = p.add_subparsers(dest="command", required=True)
    doctor = sub.add_parser("doctor", help="check the installed skill set and both calculators locally")
    doctor.add_argument("--check-shell", action="store_true", help="probe the Windows CLI sandbox, no model")
    doctor.add_argument("--project", type=Path, default=Path.cwd())
    doctor.add_argument("--profile", help="optional existing Codex CLI profile for the probe")
    commands = dict(init="create a study without issuing work", start="create and run a study",
                    run="work until stopped or the limit is reached", status="show usage and pending jobs",
                    pause="let in-flight requests finish, issue no more", resume="allow new requests",
                    extend="add calls to the current limit", change="add evidence, ideas or guidance",
                    recover="mark a lost job unknown", retry="authorize another paid attempt",
                    claim="take a task for a host worker", submit="complete a host task",
                    export="write the audit trail without live tickets", report="write a Markdown summary",
                    recall="retrieve prior decisions, debates, reviews or sources by topic or ID",
                    audit="verify frozen samples and tally observed behavior")
    for name, help_text in commands.items():
        c = sub.add_parser(name, help=help_text, allow_abbrev=False)
        c.add_argument("folder", type=Path)
        if name in {"init", "start"}:
            source = c.add_mutually_exclusive_group(required=True)
            source.add_argument("--study", help="UTF-8 study JSON or - for stdin")
            source.add_argument("--goal", help="one research question")
            c.add_argument("--criterion", help="comparison criterion for --goal")
            c.add_argument("--library", action="append", type=Path, default=[],
                           help="approved text file or folder relative to project (repeatable)")
            c.add_argument("--crossref", action="append", default=[],
                           help="send this public query or DOI to Crossref (repeatable)")
            c.add_argument("--local-query", default="", help="local search terms")
            c.add_argument("--project", type=Path, default=Path.cwd(), help="Codex project root")
            c.add_argument("--profile", help="optional existing Codex CLI profile")
            c.add_argument("--prefer-mxc", action="store_true", help="prefer the Windows MXC sandbox for this study")
            c.add_argument("--model", help="requested Codex CLI model for the entire study")
            c.add_argument("--calls", type=int, default=24, help="maximum dispatched tasks")
            c.add_argument("--workers", type=int, help="default 2, single-author mode uses 1")
            c.add_argument("--at", type=int, nargs="+", default=[], help="freeze cumulative call counts")
            comparison = c.add_mutually_exclusive_group()
            comparison.add_argument("--single", action="store_true", help="run the serial single-author control")
            comparison.add_argument("--ablate", choices=["evolution", "meta-review"],
                                    help="omit revision tasks or shared meta-review for an experiment")
        if name in {"start", "run"}:
            c.add_argument("--codex", action="store_true", required=True,
                           help="use the signed-in Codex CLI, consumes model quota")
            c.add_argument("--timeout", type=int, default=300, help="seconds per CLI task")
        if name in {"start", "run", "claim"}:
            c.add_argument("--until", type=int, help="stop issuing at this cumulative call count")
        if name in {"recover", "retry"}:
            c.add_argument("job", type=int)
        if name == "retry":
            c.add_argument("--reason", required=True)
        if name == "extend":
            c.add_argument("amount", type=int)
            c.add_argument("--at", type=int, nargs="+", default=[], help="future cumulative call counts")
        if name == "claim":
            c.add_argument("--worker", required=True)
        if name in {"submit", "change"}:
            c.add_argument("file", help="UTF-8 JSON or - for stdin")
        if name == "recall":
            c.add_argument("--query", default="", help="rank by topic")
            c.add_argument("--target", action="append", default=[], help="favor a candidate (repeatable)")
            c.add_argument("--record", help="return one complete record, including long passages")
            c.add_argument("--revision", type=int)
        if name == "report":
            c.add_argument("--brief", action="store_true", help="decision, evidence limits, changes and next test")
        if name in {"report", "export", "audit", "recall"}:
            c.add_argument("--out", help="new output file, stdout by default")
    args = p.parse_args()
    if getattr(args, "timeout", 1) <= 0 or (getattr(args, "until", None) is not None and args.until <= 0):
        p.error("timeout and until must be positive")
    return args


def initialize(args):
    if args.study:
        require(args.criterion is None, "set criterion inside the study file")
        study = read(args.study)
    else:
        study = dict(goal=args.goal, criterion=args.criterion or "解释已有观察并提出能区分替代解释的检验",
                     cases={}, sources={})
    project = args.project.resolve(strict=True)
    require(project.is_dir(), "project must be a directory")
    if args.profile:
        require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", args.profile), "invalid profile name")
    check_study(study)
    intake(study, project, args.library, args.local_query, args.crossref)
    if args.model:
        require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]*", args.model), "invalid model name")
    flow = Single() if args.single else Supervisor()
    workers = args.workers if args.workers is not None else (1 if args.single else 2)
    require(not args.single or workers == 1, "single author requires one worker")
    config = dict(mode="single" if args.single else "team", study=study, study_hash=digest(study),
                  project=str(project), profile=args.profile, model=args.model, skills=flow.skills,
                  ablate=args.ablate, prefer_mxc=args.prefer_mxc, engine=engine_hash(),
                  limit=args.calls, workers=workers,
                  points=sorted(set([*args.at, args.calls])))
    create(args.folder, config)
    with transaction(args.folder) as tx:
        flow.advance(tx)


def load_flow(tx):
    config = tx.s["config"]
    if "engine" in config:
        require(config["engine"] == engine_hash(), "runtime changed since initialization")
    flow = Single() if config["mode"] == "single" else Supervisor()
    require(flow.skills == config["skills"], "installed methods differ from the original study")
    return flow


def local_worker(folder, platform=os.name):
    """Reuse a working Windows probe. A failed launch may only apply to the previous host."""
    with transaction(folder, write=False) as tx:
        config, probe = tx.s["config"], tx.s.get("shell_probe")
    worker = Codex(config["model"], project=config.get("project"), profile=config.get("profile"),
                   prefer_mxc=config.get("prefer_mxc", False))
    if platform != "nt" or worker.prefer_mxc:
        return worker
    if not probe or not any(probe.values()):
        result = worker.check_shell()
        with transaction(folder) as tx:
            # A concurrent terminal may have established a working preference during the probe.
            previous = tx.s.get("shell_probe", {})
            if not any(previous.values()) and previous != result:
                tx.s["shell_probe"] = result
                tx.event("shell_probe", **result)
            probe = tx.s["shell_probe"]
    if not probe["default"]:
        if probe["prefer_mxc"]:
            worker.prefer_mxc = True
            print("Default command probe failed. Using the working MXC preference for this study.",
                  file=sys.stderr)
        else:
            print("Windows command startup not confirmed. Check tool receipts. "
                  "A later run will recheck from the terminal that starts it.", file=sys.stderr)
    return worker


def control(tx, args):
    op = args.command
    if op in ("pause", "resume"):
        tx.pause(op == "pause")
    elif op == "recover":
        tx.recover(args.job)
    elif op == "retry":
        tx.retry(args.job, args.reason)
    elif op == "extend":
        tx.extend(args.amount, args.at)
    elif op == "change":
        require(tx.s["config"]["mode"] == "team", "intervention is only available in team mode")
        load_flow(tx).change(tx, args.payload)
    elif op == "claim":
        require(args.worker.strip(), "empty worker identifier")
        item = tx.claim(load_flow(tx), "host/" + args.worker, args.until)
        if item:
            item["prompt"] = prompt(item["packet"])
        return dict(task=item, status=tx.status())
    elif op == "submit":
        data = args.payload
        require(isinstance(data, dict) and isinstance(data.get("ticket"), str), "expected host ticket")
        call = tx.lookup(data["ticket"])
        require(call["worker"].startswith("host/"), "not a host job")
        receipt = data.get("receipt", {})
        require(isinstance(receipt, dict) and set(receipt) <= {
            "tokens", "context", "model", "tools", "tool_failures"}, "unsupported receipt")
        for field in ("tools", "tool_failures"):
            counts = receipt.get(field, {})
            require(isinstance(counts, dict) and all(
                re.fullmatch(r"[a-zA-Z0-9._-]{1,80}", k) and type(v) is int and v >= 0
                for k, v in counts.items()), "expected tool counts")
        require(all(n <= receipt.get("tools", {}).get(k, 0)
                    for k, n in receipt.get("tool_failures", {}).items()), "invalid tool failure count")
        for k in ("context", "model"):
            if k in receipt:
                require(isinstance(receipt[k], str) and receipt[k].strip(), f"invalid {k}")
        receipt["provider"] = "host"
        tx.complete(load_flow(tx), data["ticket"], data["result"], receipt)
    return tx.status()


def main():
    args = parse()
    if args.command == "doctor":
        info = dict(installed=Supervisor().skills, calculators="verified", engine=engine_hash(), model_calls=0)
        if args.check_shell:
            info["shell"] = Codex(project=args.project, profile=args.profile).check_shell()
        output(info)
        return 0
    if args.command in {"init", "start"}:
        initialize(args)
    if args.command in {"run", "start"}:
        with transaction(args.folder, write=False) as tx:
            flow = load_flow(tx)
        worker = local_worker(args.folder)

        def show(item):
            packet = item["packet"]
            print(f"#{item['call']} {packet['role']} {packet['action']}", file=sys.stderr, flush=True)

        state = asyncio.run(drive(args.folder, flow, worker, until=args.until,
                                  timeout=args.timeout, progress=show))
        output(state)
        return 2 if state["status"] == "needs_resolution" else 0
    if args.command == "recall":
        with transaction(args.folder, write=False) as tx:
            found = recall(tx.s, args.query, args.target, record=args.record, revision=args.revision)
        output(found, args.out)
        return 0
    if args.command in {"export", "report", "audit"}:
        with transaction(args.folder, write=False) as tx:
            snapshot = tx.snapshot()
        if args.command == "report":
            output(report(snapshot, brief=args.brief), args.out)
        elif args.command == "audit":
            output(audit(snapshot), args.out)
        else:
            output(snapshot, args.out)
        return 0
    if args.command in {"submit", "change"}:
        args.payload = read(args.file)
    with transaction(args.folder, write=args.command not in {"init", "status"}) as tx:
        result = control(tx, args)
    output(result)
    return 0


if __name__ == "__main__":
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    try:
        sys.exit(main())
    except (ValueError, OSError, KeyError, TypeError, sqlite3.Error) as exc:
        sys.exit(f"research: {exc}")
    except KeyboardInterrupt:
        sys.exit("interrupted; check status and resolve any lost task before retrying")
