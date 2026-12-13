"""Standalone, read-only task preparation and result validation."""

import argparse
import json
from pathlib import Path

from .files import digest, encode, read_json
from .literature.inputs import research_inputs
from .methods import NAMES, export, read_skill, versions
from .workflow.assessment import FOCUS, review_job, verdict_for


def register(commands) -> None:
    skills = commands.add_parser("skills", help="查看或导出独立科研 Skills，准备和核查独立审查任务")
    actions = skills.add_subparsers(required=True, dest="action")
    actions.add_parser("list", help="列出内置方法、版本和内容哈希")
    show = actions.add_parser("show", help="输出一个完整的 SKILL.md")
    show.add_argument("name", choices=NAMES)
    out = actions.add_parser("export", help="导出到新目录，不修改全局配置")
    out.add_argument("directory", type=Path)
    out.add_argument("names", nargs="*", help="省略时导出全部")
    review = actions.add_parser("review", help="生成独立审查请求，或用相同契约核验答复")
    review.add_argument("goal", type=Path)
    review.add_argument("--project", default="pilot")
    review.add_argument("--context", type=Path)
    review.add_argument("--evidence", type=Path)
    review.add_argument("--evidence-sha256")
    review.add_argument("--gap")
    review.add_argument("--role", choices=("solo", *FOCUS), default="solo")
    review.add_argument("--response", type=Path, help="读取独立审查 JSON 并核对引用和目标")


def command(args: argparse.Namespace) -> None:
    if args.action == "show":
        print(read_skill(args.name)[1], end="")
        return
    if args.action == "export":
        export(args.directory, args.names)
        print(args.directory.resolve())
        return
    if args.action == "list":
        result = [read_skill(name)[0] for name in NAMES]
    else:
        inputs, audit = research_inputs(args.goal, args.project, args.evidence, args.context,
                                        args.evidence_sha256, args.gap)
        targets = {inputs.question.id: inputs.question.model_dump()}
        job = review_job(inputs, f"assess-{args.role}", args.role, targets, (), versions())
        result = {"skill": read_skill("crux-review")[0], "task_sha256": job.key(),
                  "inputs_sha256": digest(encode(inputs.model_dump()))}
        if args.response:
            answer = job.output.model_validate(read_json(args.response))
            job.check(answer)
            reviews = answer.model_dump()["reviews"]
            outcome, reasons = verdict_for(inputs, [dict(r, role=args.role) for r in reviews], audit)
            result.update(outcome=outcome, reasons=reasons, reviews=reviews)
        else:
            result.update(request=job.request.model_dump(), schema=job.output.model_json_schema())
    print(json.dumps(result, ensure_ascii=False, indent=2))
