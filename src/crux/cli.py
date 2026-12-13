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
from .blind import export_blind, score_blind
from .budget import budget_status, create_budget, load_budget
from .comparison import FACTORS, compare, contrast
from .config import MODE_NAMES, Config
from .diagnostics import diagnose
from .experiments import cli as experiment, paper_cli
from .files import read_json
from .literature.inputs import research_inputs
from .labeling import label_pairs
from .literature import cli as literature
from . import skill_cli
from .methods import versions
from .protocol import freeze, verify_plan
from .storage import RunSpec, now, verify
from .workflow.assessment import FOCUS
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


def mode_name(summary: dict) -> str:
    legacy = "single" if summary["workflow"] == "baseline" else "multi"
    return MODE_NAMES[summary.get("agent_mode", legacy)]


def preview(config: Config) -> str:
    """Describe how the selected mode uses a budget, without invoking an adapter."""
    limits = config.limits
    count = config.generation.initial_count
    if config.agent_mode == "single":
        cap = min(limits.max_agent_invocations, limits.max_retries + 1)
        return (f"assess 综合审查，ideate 一次生成 {count} 个候选。"
                f"每个工作流 1 个任务，含重试最多调用 {cap} 次。")
    return (f"assess 分 {len(FOCUS)} 个视角审查，ideate 用 {config.generation.workers} 路生成 "
            f"{count} 个初始候选，最多比较 {config.ranking.max_matches} 场、演化 "
            f"{config.evolution.max_rounds} 轮。每次运行含重试最多调用 "
            f"{limits.max_agent_invocations} 次。")


def show(path: Path, summary: dict) -> int:
    print(f"{summary['status']} · {mode_name(summary)} · {summary['calls']} 次调用 · {path / 'report.md'}")
    if "parent" in summary:
        print(f"其中 {summary['parent']['inherited_calls']} 次沿用原运行结果")
    if summary.get("skipped_matches"):
        print("排名不完整，已跳过失败比较。", file=sys.stderr)
    if summary.get("reason"):
        print(summary["reason"], file=sys.stderr)
    return {"succeeded": 0, "paused": 0, "cancelled": 130}.get(summary["status"], 1)


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="crux", description="本地科研工作流")
    root.add_argument("--version", action="version", version=f"crux {version('crux')}")
    commands = root.add_subparsers(required=True, dest="command")
    skill_cli.register(commands)
    literature.register(commands)
    experiment.register(commands)
    paper_cli.register(commands)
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
    for name, help_text in [("design", "冻结实验计划，不执行代码"), ("verify-plan", "复核实验协议及文件")]:
        plan = commands.add_parser(name, help=help_text)
        plan.add_argument("run", type=Path, help="通过核验的 ideate 运行目录")
        plan.add_argument("plan", type=Path, help="计划 JSON")
        plan.add_argument("lock", type=Path, help="冻结记录路径")
        if name == "verify-plan":
            plan.add_argument("--sha256", required=True, help="冻结时独立保存的 SHA256")
    comparison = commands.add_parser("compare", help="对照同一工作流的单智能体与多智能体运行")
    comparison.add_argument("single", type=Path, help="单智能体目录，或指定 --factor 时的多智能体对照组")
    comparison.add_argument("multi", type=Path, help="同题、同预算的多智能体运行目录")
    comparison.add_argument("--factor", choices=tuple(FACTORS), help="比较只改变一个选项的两次多智能体构思")
    for name, description in [("blind", "导出打乱顺序的初始候选和空白复核表"),
                              ("score-blind", "核对人工标注和原运行的文本近邻提示")]:
        cmd = commands.add_parser(name, help=description)
        cmd.add_argument("run", type=Path, help="已完成的 ideate 或 baseline 运行目录")
        cmd.add_argument("directory", type=Path, help="复核材料目录，导出时须为新目录")
        cmd.add_argument("--other", type=Path, help="混入另一组同题同配置的初始候选")
        if name == "score-blind":
            cmd.add_argument("--labels", type=Path, help="收到的标注 JSON，默认用 review/labels.json")
            cmd.add_argument("--sha256", help="独立保存的导出校验值")
    labeling = commands.add_parser("label", help="在终端逐对复核匿名材料，自动保存并可继续")
    labeling.add_argument("review", type=Path, help="只需公开的 review 目录")
    labeling.add_argument("output", type=Path, help="个人标注 JSON，重复使用同一路径可继续")
    labeling.add_argument("--reviewer", required=True, help="个人代号，例如 R01")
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
        "assess": "综合或分角色审查方案的证据、方法与实验设计",
        "ideate": "单智能体构思或多智能体生成、审查、比较与演化",
        "baseline": "同题单 Agent 基线",
    }.items():
        cmd = commands.add_parser(name, help=description)
        cmd.add_argument("goal", type=Path, help="UTF-8 研究目标")
        cmd.add_argument("--project", default="pilot")
        cmd.add_argument("--context", type=Path, help="附加约束或方案正文")
        cmd.add_argument("--evidence", type=Path, help="证据 JSON 数组或 literature audit 目录")
        cmd.add_argument("--evidence-sha256", help="核对文献核查目录的独立清单哈希")
        cmd.add_argument("--gap", help="从 literature gaps 目录选取待研究问题和对照依据")
        cmd.add_argument("--skills", action="store_true", help="使用本包的科研方法，记录版本和原文")
        cmd.add_argument("--config", type=Path, help="工作流配置 JSON")
        if name != "baseline":
            cmd.add_argument("--mode", "--agent-mode", choices=tuple(MODE_NAMES),
                             help="本次智能体模式，覆盖配置文件中的 agent_mode，默认 multi")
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
        if args.command == "experiment":
            return experiment.command(args)
        if args.command == "paper":
            return paper_cli.command(args)
        if args.command == "skills":
            skill_cli.command(args)
            return 0
        if args.command == "budget":
            if args.action == "create":
                create_budget(args.workspace, args.name, args.backend, args.max_calls)
            print(json.dumps(budget_status(args.workspace, args.name), ensure_ascii=False, indent=2))
            return 0
        if args.command == "design":
            print(freeze(args.run, args.plan, args.lock))
            return 0
        if args.command == "verify-plan":
            verify_plan(args.run, args.plan, args.lock, args.sha256)
            print("核验通过。实验仍待人工批准。")
            return 0
        if args.command == "compare":
            result = (contrast(args.single, args.multi, args.factor) if args.factor
                      else compare(args.single, args.multi))
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        if args.command in ("blind", "score-blind"):
            runs = [args.run, args.other] if args.other else [args.run]
            if args.command == "blind":
                print(export_blind(runs, args.directory))
            else:
                report = score_blind(runs, args.directory, args.labels, args.sha256)
                print(json.dumps(report, ensure_ascii=False, indent=2))
            return 0
        if args.command == "diagnose":
            print(json.dumps(diagnose(*args.run), ensure_ascii=False, indent=2))
            return 0
        if args.command == "label":
            try:
                label_pairs(args.review, args.output, args.reviewer)
            except KeyboardInterrupt:
                print("已中断，已保存的判断仍可继续。", file=sys.stderr)
                return 130
            return 0
        if args.command == "replay":
            print(json.dumps(asyncio.run(replay_run(args.run)), ensure_ascii=False))
            return 0
        if args.command == "verify":
            result = verify(args.run)
            print(f"校验通过 · {mode_name(result)} · {result['status']} · {args.run}")
            return 0
        if args.command in ("resume", "retry"):
            adapter = CodexAdapter() if args.backend == "codex" else FakeAdapter()
            if args.command == "retry":
                return show(*asyncio.run(retry(args.run, adapter, args.pause_after,
                                               skip_failed_matches=args.skip_failed_matches,
                                               budget=args.budget)))
            return show(*asyncio.run(resume(args.run, adapter, args.pause_after)))
        inputs, literature_audit = research_inputs(args.goal, args.project, args.evidence, args.context,
                                                  args.evidence_sha256, args.gap)
        skills = versions() if args.skills else None
        config = Config.model_validate(read_json(args.config)) if args.config else Config()
        if getattr(args, "mode", None):
            config = config.with_mode(args.mode)
        if args.command == "check":
            print(f"{inputs.question.project_id} · {MODE_NAMES[config.agent_mode]} · "
                  f"{len(inputs.evidence)} 条证据")
            print(preview(config))
            if literature_audit:
                print("文献核查", literature_audit["manifest_sha256"], literature_audit["metrics"])
                if args.gap:
                    print("待查问题", args.gap, literature_audit["gap"]["disposition"])
            if skills:
                print("科研方法包", json.dumps(skills, ensure_ascii=False))
            return 0
        budget = load_budget(args.workspace, args.budget, args.backend) if args.budget is not None else None
        spec = RunSpec(workflow=args.command, inputs=inputs, config=config,
                       backend=args.backend, created_at=now(), budget=budget, skills=skills,
                       literature=literature_audit)
        adapter = CodexAdapter() if args.backend == "codex" else FakeAdapter()
        return show(*asyncio.run(start(args.workspace, spec, adapter, args.pause_after)))
    except (OSError, ValueError, sqlite3.Error, RecursionError) as exc:
        print(f"crux: {exc}", file=sys.stderr)
        return 2
