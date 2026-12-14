"""Command line entry point."""

import argparse
import asyncio
import json
import sqlite3
import sys
from importlib.metadata import version
from pathlib import Path

from .adapters.codex import CodexAdapter
from .adapters.fake import FakeAdapter
from .budget import budget_status, create_budget, load_budget
from .comparison import compare, matched_baseline
from .config import Config
from .diagnostics import diagnose
from .files import read_json
from .literature.inputs import research_inputs
from .literature.retrieval import load_library
from .literature import cli as literature
from .models import ScientistInput
from .workflow.steering import steer
from .storage import RunSpec, now, verify
from .workflow.replay import replay_run
from .workflow.runner import resume, retry, start


def positive(value: str) -> int:
    if int(value) < 1:
        raise argparse.ArgumentTypeError("需要正整数")
    return int(value)


def execution_options(cmd: argparse.ArgumentParser) -> None:
    cmd.add_argument("--backend", choices=["fake", "codex"], default="fake",
                     help="默认 fake。显式指定 codex 将发送输入并消耗账号额度")
    cmd.add_argument("--pause-after", type=positive, help="本次新增调用 N 次后在下一次领取前暂停")


def show(path: Path, summary: dict) -> int:
    print(f"{summary['status']} · {summary['workflow']} · {summary['calls']} 次调用 · {path / 'report.md'}")
    if "parent" in summary:
        print(f"其中 {summary['parent']['inherited_calls']} 次沿用原运行结果")
    if summary.get("skipped_matches"):
        print("排名不完整，已跳过失败比较。", file=sys.stderr)
    if summary.get("reason"):
        print(summary["reason"], file=sys.stderr)
    return {"succeeded": 0, "paused": 0, "cancelled": 130}.get(summary["status"], 1)


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="crux", description="Crux · Co-Scientist 本地假设探索与审查")
    root.add_argument("--version", action="version", version=f"crux {version('crux')}")
    commands = root.add_subparsers(required=True, dest="command")
    literature.register(commands)
    budget = commands.add_parser("budget", help="创建或查看工作区内共享的调用上限")
    actions = budget.add_subparsers(required=True, dest="action")
    for action, title in [("create", "新建额度，不能覆盖已有记录"), ("show", "查看已占用和剩余额度")]:
        item = actions.add_parser(action, help=title)
        item.add_argument("name", help="同一工作区内唯一的预算名称")
        item.add_argument("--workspace", type=Path, default=Path("workspace"))
        if action == "create":
            item.add_argument("--max-calls", type=positive, required=True, help="跨运行的调用上限")
            item.add_argument("--backend", choices=["fake", "codex"], default="fake",
                              help="仅指定适用的后端，创建时不发起调用")
    solo = commands.add_parser("baseline", help="用已完成探索的原始输入和调用次数运行单智能体对照")
    solo.add_argument("run", type=Path, help="已完成的 Co-Scientist 探索目录")
    solo.add_argument("--budget", help="为对照组选用共享预算，默认沿用原预算绑定")
    execution_options(solo)
    comparison = commands.add_parser("compare", help="核对同题同预算的单智能体基线与 Co-Scientist 探索")
    comparison.add_argument("baseline", type=Path)
    comparison.add_argument("ideate", type=Path)
    follow = commands.add_parser("steer", help="用研究者的新目标、反馈或选定候选开启新探索")
    follow.add_argument("run", type=Path)
    follow.add_argument("feedback", type=Path, help="新目标、约束、意见、人工假设或指定候选的审查 JSON")
    execution_options(follow)
    verify_cmd = commands.add_parser("verify", help="核验运行目录的文件与哈希清单")
    verify_cmd.add_argument("run", type=Path)
    replay_cmd = commands.add_parser("replay", help="仅用已完成的任务记录重算工作流，不调用模型")
    replay_cmd.add_argument("run", type=Path)
    diagnostic = commands.add_parser("diagnose", help="离线核验运行和前序重试，输出耗时、失败阶段与用量 JSON")
    diagnostic.add_argument("run", type=Path, nargs="+", help="可给出多个目录，共同前序只计一次")
    resume_cmd = commands.add_parser("resume", help="恢复已暂停或中断的运行，不重复成功任务")
    resume_cmd.add_argument("run", type=Path)
    execution_options(resume_cmd)
    retry_cmd = commands.add_parser("retry", help="从失败运行新建一次试跑，复用已校验的成功任务")
    retry_cmd.add_argument("run", type=Path)
    retry_cmd.add_argument("--budget", help="为原先未绑定共享预算的运行指定本次重试预算")
    retry_cmd.add_argument("--skip-failed-matches", action="store_true",
                           help="明确跳过失败的成对比较并标记排名不完整。审查仍为必需")
    execution_options(retry_cmd)
    for name, description in {
        "check": "校验研究目标、证据和预算，不调用模型",
        "ideate": "Co-Scientist 生成、审查、比较、演化与研究综述",
    }.items():
        cmd = commands.add_parser(name, help=description)
        cmd.add_argument("goal", type=Path, help="UTF-8 研究目标")
        cmd.add_argument("--project", default="pilot")
        cmd.add_argument("--context", type=Path, help="附加约束或方案正文")
        cmd.add_argument("--evidence", type=Path, help="证据 JSON 数组或 literature audit 目录")
        cmd.add_argument("--evidence-sha256", help="核对文献核查目录的独立清单哈希")
        cmd.add_argument("--library", type=Path, help="授权检索已筛选的文献采集目录，在线后端会收到命中的片段")
        cmd.add_argument("--library-sha256", help="核对文献采集目录的独立清单哈希")
        cmd.add_argument("--scientist", type=Path, help="研究者的约束、评价标准、意见和自拟假设 JSON")
        cmd.add_argument("--config", type=Path, help="工作流配置 JSON")
        if name != "check":
            cmd.add_argument("--workspace", type=Path, default=Path("workspace"))
            cmd.add_argument("--budget", help="同时受已创建的共享调用预算约束")
            execution_options(cmd)
    return root


def main(argv: list[str] | None = None) -> int:
    if sys.platform == "win32":
        for stream in (sys.stdout, sys.stderr):
            if hasattr(stream, "reconfigure") and not stream.isatty():
                stream.reconfigure(encoding="utf-8")
    args = parser().parse_args(argv)
    try:
        if args.command == "literature":
            return literature.command(args)
        if args.command == "budget":
            if args.action == "create":
                create_budget(args.workspace, args.name, args.backend, args.max_calls)
            print(json.dumps(budget_status(args.workspace, args.name), ensure_ascii=False, indent=2))
            return 0
        if args.command == "compare":
            print(json.dumps(compare(args.baseline, args.ideate), ensure_ascii=False, indent=2))
            return 0
        if args.command == "diagnose":
            print(json.dumps(diagnose(*args.run), ensure_ascii=False, indent=2))
            return 0
        if args.command == "replay":
            print(json.dumps(asyncio.run(replay_run(args.run)), ensure_ascii=False))
            return 0
        if args.command == "verify":
            result = verify(args.run)
            print(f"校验通过 · {result['workflow']} · {result['status']} · {args.run}")
            return 0
        if args.command in ("steer", "baseline"):
            if args.command == "steer":
                workspace, spec = steer(args.run, args.feedback, args.backend)
            else:
                workspace, spec = matched_baseline(args.run, args.backend, args.budget)
            adapter = CodexAdapter() if args.backend == "codex" else FakeAdapter()
            return show(*asyncio.run(start(workspace, spec, adapter, args.pause_after)))
        if args.command in ("resume", "retry"):
            adapter = CodexAdapter() if args.backend == "codex" else FakeAdapter()
            if args.command == "retry":
                return show(*asyncio.run(retry(args.run, adapter, args.pause_after,
                                               skip_failed_matches=args.skip_failed_matches,
                                               budget=args.budget)))
            return show(*asyncio.run(resume(args.run, adapter, args.pause_after)))
        inputs, audit = research_inputs(args.goal, args.project, args.evidence, args.context,
                                        args.evidence_sha256)
        scientist = ScientistInput.model_validate(read_json(args.scientist)) if args.scientist else None
        if args.library_sha256 and not args.library:
            raise ValueError("--library-sha256 requires --library")
        library = load_library(args.library, args.library_sha256) if args.library else None
        config = Config.model_validate(read_json(args.config)) if args.config else Config()
        checking = args.command == "check"
        backend = "fake" if checking else args.backend
        budget = None
        if not checking and args.budget is not None:
            budget = load_budget(args.workspace, args.budget, backend)
        spec = RunSpec(workflow="ideate", inputs=inputs, config=config,
                       backend=backend, created_at=now(), budget=budget, scientist=scientist, literature=audit,
                       library=library)
        if checking:
            print(f"{inputs.question.project_id} · Co-Scientist · {len(inputs.evidence)} 条证据 · "
                  f"{len(spec.seeds)} 项人工候选")
            print(f"生成 {config.generation.initial_count} 个初始候选，最多比较 {config.ranking.max_matches} 场、"
                  f"演化 {config.evolution.max_rounds} 轮。含重试最多调用 {config.limits.max_agent_invocations} 次。")
            if audit:
                print("文献核查", audit["manifest_sha256"], audit["metrics"])
            if library:
                print(f"本地文献库 {len(library.passages)} 段正文 · {library.manifest_sha256}")
            if not inputs.evidence and not library:
                print("缺少证据，无法进入锦标赛。")
            return 0
        adapter = CodexAdapter() if args.backend == "codex" else FakeAdapter()
        return show(*asyncio.run(start(args.workspace, spec, adapter, args.pause_after)))
    except (OSError, ValueError, sqlite3.Error, RecursionError) as exc:
        print(f"crux: {exc}", file=sys.stderr)
        return 2
