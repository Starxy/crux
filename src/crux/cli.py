"""Command line entry point."""

import argparse
import sys
from importlib.metadata import version
from pathlib import Path

from .config import Config
from .files import load_inputs, read_json


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="crux", description="本地科研工作流")
    root.add_argument("--version", action="version", version=f"crux {version('crux')}")
    commands = root.add_subparsers(required=True, dest="command")
    check = commands.add_parser("check", help="校验研究目标、证据和预算，不调用模型")
    check.add_argument("goal", type=Path, help="UTF-8 研究目标")
    check.add_argument("--project", default="pilot")
    check.add_argument("--context", type=Path, help="附加约束或方案正文")
    check.add_argument("--evidence", type=Path, help="证据 JSON 数组")
    check.add_argument("--config", type=Path, help="工作流配置 JSON")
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
        print(f"{inputs.question.project_id}: {len(inputs.evidence)} 条证据，"
              f"最多调用 {config.limits.max_agent_invocations} 次")
        return 0
    except (OSError, ValueError) as exc:
        print(f"crux: {exc}", file=sys.stderr)
        return 2
