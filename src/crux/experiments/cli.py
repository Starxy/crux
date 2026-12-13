"""Explicit consent is a CLI input, never inferred from a proposed plan."""

import json
from pathlib import Path

from ..files import encode
from .pipeline import PHASES, run
from .policy import read_case


def register(commands):
    cli = commands.add_parser("experiment", help="在冻结计划上运行受限的数值 CPU 样例")
    actions = cli.add_subparsers(required=True, dest="action")
    for name in ("request", *PHASES, "verify"):
        action = actions.add_parser(name)
        action.add_argument("run", type=Path, help="原多智能体构思运行")
        action.add_argument("plan", type=Path)
        action.add_argument("lock", type=Path)
        action.add_argument("--sha256", required=True, help="独立保管的冻结协议哈希")
        if name == "request":
            action.add_argument("out", type=Path, help="写入未批准的审批表 JSON")
        elif name != "verify":
            auth = action.add_mutually_exclusive_group(required=True)
            auth.add_argument("--approval", type=Path, help="独立核实并填写的人工审批记录")
            auth.add_argument("--fixture", action="store_true", help="仅允许包内合成样例和 Fake 输入")


def command(args):
    case = read_case(args.run, args.plan, args.lock, args.sha256)
    if args.action == "request":
        with args.out.open("xb") as stream:
            stream.write(encode(case.request()))
        print(json.dumps({"scope": case.scope, "request": str(args.out)}, ensure_ascii=False))
        return 0
    authorization = None if args.action == "verify" else case.authorize(args.approval, args.fixture)
    session = run(case, args.action, authorization)
    print(json.dumps({"directory": str(case.path), "approval": session.approval["kind"],
                      "backend": case.spec.backend, "phases": session.results, "sha256": session.previous},
                     ensure_ascii=False))
    if args.action == "verify":
        return 0
    return int(session.results[args.action]["outcome"] in {"execution_failed", "baseline_mismatch"})
