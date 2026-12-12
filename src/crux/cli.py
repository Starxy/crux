"""Command line entry point."""

import argparse
import asyncio
import sys
from importlib.metadata import version
from pathlib import Path

from .adapters.fake import FakeAdapter
from .config import Config
from .files import load_inputs, read_json
from .storage import RunSpec, now
from .workflow.runner import start


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="crux", description="本地科研工作流")
    root.add_argument("--version", action="version", version=f"crux {version('crux')}")
    commands = root.add_subparsers(required=True, dest="command")
    for name, description in {
        "check": "校验研究目标、证据和预算，不调用模型",
        "assess": "独立审查方案的证据、方法与实验设计",
        "ideate": "生成候选、独立审查、比较并演化",
        "baseline": "同题单 Agent 基线",
    }.items():
        cmd = commands.add_parser(name, help=description)
        cmd.add_argument("goal", type=Path, help="UTF-8 研究目标")
        cmd.add_argument("--project", default="pilot")
        cmd.add_argument("--context", type=Path, help="附加约束或方案正文")
        cmd.add_argument("--evidence", type=Path, help="证据 JSON 数组")
        cmd.add_argument("--config", type=Path, help="工作流配置 JSON")
        if name != "check":
            cmd.add_argument("--workspace", type=Path, default=Path("workspace"))
            cmd.add_argument("--backend", choices=["fake"], default="fake")
    return root


def main(argv: list[str] | None = None) -> int:
    if sys.platform == "win32":
        for stream in (sys.stdout, sys.stderr):
            if hasattr(stream, "reconfigure") and not stream.isatty():
                stream.reconfigure(encoding="utf-8")
    args = parser().parse_args(argv)
    try:
        inputs = load_inputs(args.goal, args.project, args.evidence, args.context)
        config = Config.model_validate(read_json(args.config)) if args.config else Config()
        if args.command == "check":
            print(f"{inputs.question.project_id}: {len(inputs.evidence)} 条证据，"
                  f"最多调用 {config.limits.max_agent_invocations} 次")
            return 0
        spec = RunSpec(workflow=args.command, inputs=inputs, config=config,
                       backend=args.backend, created_at=now())
        path, summary = asyncio.run(start(args.workspace, spec, FakeAdapter()))
        print(f"{summary['status']} · {summary['calls']} 次调用 · {path / 'report.md'}")
        if summary.get("reason"):
            print(summary["reason"], file=sys.stderr)
        return {"succeeded": 0, "cancelled": 130}.get(summary["status"], 1)
    except (OSError, ValueError) as exc:
        print(f"crux: {exc}", file=sys.stderr)
        return 2
