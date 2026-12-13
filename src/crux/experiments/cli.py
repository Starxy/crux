"""Explicit consent is a CLI input, never inferred from a proposed plan."""

import json
from pathlib import Path

from ..files import digest, encode, read_json
from .claims import check_claim, claim
from .feedback import feedback
from .pipeline import PHASES, run
from .policy import read_case
from .proposals import propose, verify_proposal


def register(commands):
    cli = commands.add_parser("experiment", help="在冻结计划上运行受限的数值 CPU 样例")
    actions = cli.add_subparsers(required=True, dest="action")
    for name in ("propose", "verify-proposal", "request", *PHASES, "verify", "feedback", "claim", "check-claim"):
        action = actions.add_parser(name)
        action.add_argument("run", type=Path, help="原多智能体构思运行")
        action.add_argument("plan", type=Path)
        action.add_argument("lock", type=Path)
        action.add_argument("--sha256", required=True, help="独立保管的冻结协议哈希")
        if name == "propose":
            action.add_argument("out", type=Path, help="新目录。导入答复时生成含原数据的私有计划目录")
            action.add_argument("--response", type=Path, help="受限配置变更 JSON。不执行代码")
            action.add_argument("--development-sha256", help="可选的已验证基线或筛选阶段的清单哈希")
        elif name == "verify-proposal":
            action.add_argument("directory", type=Path)
            action.add_argument("--proposal-sha256", required=True)
        elif name == "request":
            action.add_argument("out", type=Path, help="写入未批准的审批表 JSON")
        elif name in {"verify", "feedback", "claim", "check-claim"}:
            action.add_argument("--result-sha256", help="核对最后一次已保存的阶段清单哈希")
            if name == "feedback":
                action.add_argument("out", type=Path, help="新的 Markdown 文件，可作为构思的 --context")
            elif name == "claim":
                action.add_argument("out", type=Path, help="生成已复核的结果和方法记录")
                action.add_argument("--cite", action="append", default=[], help="已核查的支持性引用，可重复")
            elif name == "check-claim":
                action.add_argument("claim", type=Path, help="待复查的结果与方法记录")
        else:
            auth = action.add_mutually_exclusive_group(required=True)
            auth.add_argument("--approval", type=Path, help="独立核实并填写的人工审批记录")
            auth.add_argument("--fixture", action="store_true", help="仅允许包内合成样例和 Fake 输入")


def command(args):
    case = read_case(args.run, args.plan, args.lock, args.sha256)
    if args.action == "propose":
        print(json.dumps(propose(case, args.out, args.response, args.development_sha256)))
        return 0
    if args.action == "verify-proposal":
        print(json.dumps(verify_proposal(case, args.directory, args.proposal_sha256)))
        return 0
    if args.action == "request":
        with args.out.open("xb") as stream:
            stream.write(encode(case.request()))
        print(json.dumps({"scope": case.scope, "request": str(args.out)}, ensure_ascii=False))
        return 0
    inspect = args.action not in PHASES
    authorization = None if inspect else case.authorize(args.approval, args.fixture)
    session = run(case, "verify" if inspect else args.action, authorization)
    if inspect and args.result_sha256 and args.result_sha256 != session.previous:
        raise ValueError("unexpected experiment result SHA256")
    if args.action == "feedback":
        with args.out.open("xb") as stream:
            stream.write(feedback(session).encode())
        print(args.out.resolve())
        return 0
    if args.action in {"claim", "check-claim"}:
        if args.action == "claim":
            record = claim(session, args.cite)
            with args.out.open("xb") as stream:
                stream.write(encode(record))
        else:
            record = check_claim(session, read_json(args.claim))
        print(json.dumps({"sha256": digest(encode(record)), "outcome": record["conclusion"]["outcome"]}))
        return 0
    print(json.dumps({"directory": str(case.path), "approval": session.approval["kind"],
                      "backend": case.spec.backend, "phases": session.results, "sha256": session.previous},
                     ensure_ascii=False))
    if args.action == "verify":
        return 0
    failures = {"execution_failed", "baseline_mismatch", "integrity_failure"}
    return int(session.results[args.action]["outcome"] in failures)
