"""Human-readable view of the structured decisions, including incomplete runs."""

import html
import re

from ..config import MODE_NAMES
from ..ranking import neighbors
from ..storage import Run

ROLES = {"domain": "领域证据", "method": "技术方法", "experiment": "实验设计", "solo": "综合意见"}
OUTCOMES = {"eligible": "可继续评估", "blocked": "阻塞", "revise": "需修订", "reject": "拒绝"}


def plain(text: str) -> str:
    # Treat model-provided Markdown (including links and images) as text.
    return re.sub(r"([\\\[\]()!*_#|~`])", r"\\\1", html.escape(" ".join(text.split())))


def items(values: list[str]) -> str:
    parts = [plain(value) for value in values]
    separator = " " if any(part.endswith(("。", "！", "？", ".")) for part in parts) else "、"
    return separator.join(parts) or "无记录"


def candidate_lines(summary: dict) -> list[str]:
    lines = ["## 待验证假设", ""]
    initial = [h for h in summary["hypotheses"] if not h["parent_ids"]]
    for a, b in neighbors(initial):
        lines += [f"- {a} 与 {b} 的主张和机制用词互为最接近，需复核能否用不同的观测区分。"]
    lines += [""]
    for idea in summary["hypotheses"]:
        key = idea["id"]
        parent = items(idea["parent_ids"]) if idea["parent_ids"] else "初始候选"
        lines += [
            f"### {key} · {parent}", "", plain(idea["statement"]), "",
            f"- 机制　{plain(idea['mechanism'])}",
            f"- 前提　{items(idea['assumptions'])}",
            f"- 竞争解释　{items(idea['competing_explanations'])}",
            f"- 预测　{items(idea['testable_predictions'])}",
            f"- 证伪条件　{items(idea['falsification_conditions'])}",
            f"- 支持　{items(idea['supporting_evidence'])}。反对　{items(idea['contradicting_evidence'])}",
        ]
        if key in summary["duplicates"]:
            lines += [f"- 与 {summary['duplicates'][key]} 重复，保留原文，跳过重复审查。"]
        if key in summary["similar"]:
            lines += [f"- 文字或机制相近，需人工区分　{items(summary['similar'][key])}"]
        lines.append("")
    return lines


def ranking_lines(summary: dict) -> list[str]:
    ranking = summary.get("ranking")
    if not ranking:
        return []
    lines = [
        "## 比较与覆盖", "",
        f"实际裁决 {ranking['pairs_judged']} / {ranking['pairs_possible']} 对。"
        "Elo 仅用于分配后续关注。未参赛者沿用初始分，弃权不更新分数。", "",
        "| 候选 | Elo | 已裁决 | 弃权 |", "|---|---:|---:|---:|",
    ]
    for row in ranking["standings"]:
        lines += [f"| {row['id']} | {row['elo']:.1f} | {row['played']} | {row['abstained']} |"]
    lines += [""]
    for a, b in ranking["disagreements"]:
        lines += [f"- {a} 与 {b} 的多次裁决有分歧，需要人工复核。"]
    for match in summary["matches"]:
        lines += [
            f"- {match['id']} · a={match['candidate_a']}，b={match['candidate_b']}，"
            f"裁决 **{match['winner']}**。{plain(match['rationale'])} "
            f"依据 {items(match['evidence_ids'])}。不确定性 {items(match['uncertainty']).rstrip('。')}。",
        ]
    return lines + [""]


def render(run: Run, summary: dict) -> str:
    spec = run.spec
    mode = spec.config.agent_mode
    lines = [
        f"# Crux · {spec.workflow} · {MODE_NAMES[mode]}", "",
        f"运行状态 **{summary['status']}** · 后端 {spec.backend} · "
        f"调用 {summary['calls']} / {spec.config.limits.max_agent_invocations}", "",
    ]
    if spec.backend == "fake":
        lines += ["> **离线模拟**。仅用于验证流程，不能用作科研判断。", ""]
    if spec.skills:
        lines += ["## 科研方法", ""]
        for name, version in sorted(spec.skills.items()):
            lines.append(f"- [{name}](skills/{name}/SKILL.md) · {version}")
        lines.append("")
    if spec.budget:
        lines += [f"共享预算 {plain(spec.budget.name)} 的总上限为 {spec.budget.max_calls} 次。"
                  "上方计数仅说明本次运行占用的任务额度。", ""]
    if "parent" in summary:
        source = summary["parent"]
        lines += [f"由失败运行 {source['run_id']} 重新启动。上方计数包含复用的 "
                  f"{source['inherited_calls']} 次调用，原运行共 {source['parent_calls']} 次。", ""]
    if summary.get("reason"):
        lines += [f"> 运行未完成。{plain(summary['reason'])}", ""]
        for name in sorted(run.hashes):
            if name.startswith("tasks/") and name.endswith("/result.json"):
                _, task, attempt, _ = name.split("/")
                prefix = f"tasks/{task}/{attempt}"
                lines += [f"- {task} 第 {attempt} 次 · [状态]({prefix}/result.json) · "
                          f"[原始响应]({prefix}/response.json)"]
        lines += [""]
    lines += ["## 研究目标", ""]
    for line in spec.inputs.question.statement.splitlines():
        if line.strip():
            lines += [plain(line.strip().removeprefix("# ").removeprefix("- ")), ""]
    if spec.inputs.question.scope:
        lines += [items(spec.inputs.question.scope), ""]
    if summary.get("stop"):
        lines += [plain(summary["stop"]), ""]
    if summary.get("skipped_matches"):
        skipped = items([m["id"] for m in summary["skipped_matches"]])
        lines += [f"> **排名不完整**。已跳过失败比较 {skipped}，没有据此更新分数。", ""]
    if summary.get("schedules"):
        lines += ["## 调度与分歧复查", "", "相似关系仅为审查提示。质疑与答辩不计分，复判单列。", ""]
        for plan in summary["schedules"]:
            step = plan["round"]
            lines += [f'- [第 {step} 轮配对](schedule/r{step}.json) · 可用调用 {plan["available_calls"]} · '
                      f'预留 {plan["reserve"]} · 剩余 {plan["remaining_calls"]} · 辩论 {plan["debate"]}']
        for graph in summary.get("graphs", []):
            step = graph["round"]
            lines += [f'- [第 {step} 轮机制与预测](graph/r{step}.json) · {len(graph["links"])} 条关联']
        for rec in summary.get("debates", []):
            lines += [f'- [{rec["candidate_a"]} 与 {rec["candidate_b"]} 的质疑和答辩]'
                      f'(debates/r{rec["round"]}.json) · 触发场次 {items(rec["matches"])} · '
                      f'复判任务 {rec["judge"]}']
        lines += [""]
    lines += ranking_lines(summary)
    if "hypotheses" in summary:
        lines += candidate_lines(summary)
    lines += ["## 程序决策", ""]
    for entry in summary["decisions"]:
        lines += [f"- {entry['target_id']} **{OUTCOMES[entry['outcome']]}**。{plain(entry['rationale'])}"]
    for selection in summary.get("selections", []):
        parents = items(selection.get("parent_ids", [selection["parent_id"]]))
        strategy = selection.get("strategy", "revision")
        lines += [f"- 第 {selection['round']} 轮选择 {parents}（{strategy}）。{selection['reason']}。"]
    if summary.get("meta_reviews"):
        lines += ["", "## 跨轮反馈", "", "采纳情况由修订者声明，需对照后续独立复审。", ""]
        for meta in summary["meta_reviews"]:
            lines += [f'### [第 {meta["applies_to"]} 轮建议](feedback/{meta["task_id"]}.json)', ""]
            for row in meta["advice"]:
                lines += [f'- {row["id"]} · {items(row["sources"])} · {plain(row["issue"])}',
                          f'  - 改动　{plain(row["action"])}', f'  - 复查　{plain(row["recheck"])}']
            for batch in summary["feedback_responses"]:
                if batch["round"] == meta["applies_to"]:
                    for answer in batch["responses"]:
                        lines += [f'- [{items(batch["children"])}](feedback/{batch["task_id"]}.json) · '
                                  f'{answer["advice_id"]} · {answer["decision"]} · {plain(answer["rationale"])}']
            lines += [""]
    if mode == "single" and spec.workflow in ("baseline", "ideate"):
        lines += ["单智能体自主构思，按返回顺序保留候选。未安排独立审查、Elo 排序或演化，"
                  "候选仍待审查。"]
    elif not summary["decisions"]:
        lines += ["尚无完整审查决策。"]
    lines += [""]
    if summary["reviews"]:
        heading = "综合审查" if mode == "single" else "独立审查"
        lines += [f"## {heading}", ""]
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
    if spec.literature:
        audit = spec.literature
        lines += [f'[原文定位、查询与核查理由](literature.json) · {audit["manifest_sha256"]}',
                  f'检索状态 {audit["search_status"]}，冲突 {audit["metrics"]["conflicts"]} 项，'
                  f'未解决 {audit["metrics"]["unresolved"]} 项。片段命中不能证明推论。', ""]
    for evidence in spec.inputs.evidence:
        lines += [
            f"- **{evidence.id}** · {evidence.verification_status} · {plain(evidence.source_id)} "
            f"({plain(evidence.locator)})。{plain(evidence.claim)}",
        ]
        if spec.literature:
            row = spec.literature["trace"][evidence.id]
            lines.append(f'  - {row["relation"]} · {row["reviewer_kind"]} · {plain(row["rationale"])}')
    if not spec.inputs.evidence:
        lines += ["没有提供证据，不能据此断言先前工作不存在。"]
    lines += [
        "", "请人工核对引用对具体论断的支持程度、反证和数据权限，再决定是否进入实验。",
        "", "[输入及设置](run.json) · [运行记录](events.jsonl) · [结构化结果](summary.json)", "",
    ]
    return "\n".join(lines)
