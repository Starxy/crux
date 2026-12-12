"""Human-readable view of the structured decisions, including incomplete runs."""

import html
import re

from ..storage import Run

ROLES = {"domain": "领域证据", "method": "技术方法", "experiment": "实验设计"}
OUTCOMES = {"eligible": "可继续评估", "blocked": "阻塞", "revise": "需修订", "reject": "拒绝"}


def plain(text: str) -> str:
    # Treat model-provided Markdown (including links and images) as text.
    return re.sub(r"([\\\[\]()!*_#|~`])", r"\\\1", html.escape(" ".join(text.split())))


def items(values: list[str]) -> str:
    return "、".join(plain(value) for value in values) or "无记录"


def render(run: Run, summary: dict) -> str:
    spec = run.spec
    lines = [
        f"# Crux · {spec.workflow}", "",
        f"运行状态 **{summary['status']}** · 后端 {spec.backend} · "
        f"调用 {summary['calls']} / {spec.config.limits.max_agent_invocations}", "",
    ]
    if spec.backend == "fake":
        lines += ["> **离线模拟**。仅用于验证流程，不能用作科研判断。", ""]
    if summary.get("reason"):
        lines += [f"> 运行未完成。{plain(summary['reason'])}", ""]
    lines += ["## 研究目标", ""]
    for line in spec.inputs.question.statement.splitlines():
        if line.strip():
            lines += [plain(line.strip().removeprefix("# ").removeprefix("- ")), ""]
    if spec.inputs.question.scope:
        lines += [items(spec.inputs.question.scope), ""]
    lines += ["## 程序决策", ""]
    for entry in summary["decisions"]:
        lines += [f"- {entry['target_id']} **{OUTCOMES[entry['outcome']]}**。{plain(entry['rationale'])}"]
    if not summary["decisions"]:
        lines += ["尚无完整审查决策。"]
    lines += ["", "## 独立审查", ""]
    for entry in summary["reviews"]:
        lines += [
            f"### {entry['target_id']} · {ROLES[entry['role']]} · {entry['verdict']}", "",
            f"- 优点　{items(entry['strengths'])}",
            f"- 局限　{items(entry['weaknesses'])}",
            f"- 支持证据　{items(entry['supporting_evidence'])}",
            f"- 反对证据　{items(entry['contradicting_evidence'])}",
            f"- 接近工作　{items(entry['nearest_work'])}",
            f"- 不确定性　{items(entry['uncertainty'])}",
            f"- 下一步　{items(entry['next_actions'])}", "",
        ]
    lines += ["## 证据与待确认事项", ""]
    for evidence in spec.inputs.evidence:
        lines += [
            f"- **{evidence.id}** · {evidence.verification_status} · {plain(evidence.source_id)} "
            f"({plain(evidence.locator)})。{plain(evidence.claim)}",
        ]
    if not spec.inputs.evidence:
        lines += ["没有提供证据，不能据此断言先前工作不存在。"]
    lines += [
        "", "请人工核对引用对具体论断的支持程度、反证和数据权限，再决定是否进入实验。",
        "", "[输入及设置](run.json) · [运行记录](events.jsonl) · [结构化结果](summary.json)", "",
    ]
    return "\n".join(lines)
