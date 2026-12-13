"""Local papers and simulated review. No model invocations or submission actions."""

import json
from pathlib import Path

from ..bundles import load, publish, snapshot
from ..files import read_json
from .paper import Event, Paper, demo_review, render
from .pipeline import run
from .policy import read_case


def register(commands):
    paper = commands.add_parser("paper", help="从已核验的结果生成草稿，逐条处理模拟评审")
    actions = paper.add_subparsers(required=True, dest="action")
    for name in ("draft", "review", "respond", "meta", "verify"):
        action = actions.add_parser(name)
        action.add_argument("run", type=Path)
        action.add_argument("plan", type=Path)
        action.add_argument("lock", type=Path)
        action.add_argument("--sha256", required=True, help="冻结协议校验值")
        if name == "draft":
            action.add_argument("claim", type=Path, help="experiment claim 生成的结果记录")
        else:
            action.add_argument("source", type=Path, help="上一步稿件目录")
            action.add_argument("--paper-sha256", help="上一版本的清单校验值")
            action.add_argument("--study", action="append", nargs=5, default=[],
                                metavar=("RUN", "PLAN", "LOCK", "PROTOCOL_SHA", "RESULT_SHA"),
                                help="另行批准并核验的补实验，核验后续版本时仍需提供")
        if name != "verify":
            action.add_argument("out", type=Path, help="新目录")
        if name == "review":
            group = action.add_mutually_exclusive_group(required=True)
            group.add_argument("--input", type=Path, help="模拟评审 JSON")
            group.add_argument("--simulate", action="store_true", help="生成两条固定的示例意见")
        if name in ("respond", "meta"):
            action.add_argument("--input", type=Path, required=True, help="逐项回应或元审查 JSON")


def command(args):
    case = read_case(args.run, args.plan, args.lock, args.sha256)
    primary = run(case, "verify")
    studies = {}
    for path, plan, lock, protocol, expected in getattr(args, "study", []):
        verified = run(read_case(Path(path), Path(plan), Path(lock), protocol), "verify")
        if verified.previous != expected or expected in studies:
            raise ValueError("unexpected or duplicate supplement")
        studies[expected] = verified
    if args.action == "draft":
        paper = Paper(record=read_json(args.claim))
    else:
        saved, parent = load(args.source, args.paper_sha256)
        paper = Paper.model_validate(snapshot(saved))
        files, state = render(primary, paper, studies)
        if files != saved:
            raise ValueError("manuscript or review files do not replay")
        if args.action == "verify":
            print(json.dumps({**state, "verified": True, "sha256": parent}))
            return 0
        if args.action != state["next"]:
            raise ValueError("expected the next action " + state["next"])
        body = demo_review().model_dump() if getattr(args, "simulate", False) else read_json(args.input)
        event = Event(parent_sha256=parent, body=body)
        if event.body.kind != args.action:
            raise ValueError("input belongs to a different paper action")
        paper = Paper(record=paper.record, events=[*paper.events, event])
    files, state = render(primary, paper, studies)
    sha = publish(args.out, files)
    print(json.dumps({**state, "directory": str(args.out), "sha256": sha}, ensure_ascii=False))
    return 0
