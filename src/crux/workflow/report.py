"""Human-readable view of the structured decisions, including incomplete runs."""

import html
import re

from ..storage import Run

ROLES = {"initial": "初筛", "full": "文献与观测审查", "deep": "前提验证与推演"}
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
    for idea in summary["hypotheses"]:
        key = idea["id"]
        origin = summary["origins"][key]
        source = {"scientist": "研究者提交", "steering": "研究者选回"}.get(origin, origin)
        parent = "基于 " + items(idea["parent_ids"]) if idea["parent_ids"] else plain(source)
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
        for row in summary["expert_comments"].get(key, []):
            lines += [f"- 研究者对原 {row['previous_id']} 的意见　{plain(row['comment'])}"]
        lines.append("")
    return lines


def ranking_lines(summary: dict) -> list[str]:
    ranking = summary.get("ranking")
    if not ranking or not ranking["standings"]:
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
    baseline = spec.workflow == "baseline"
    title = "单智能体基线" if baseline else "Co-Scientist 假设探索"
    lines = [
        f"# Crux · {title}", "",
        f"运行状态 **{summary['status']}** · 后端 {spec.backend} · "
        f"调用 {summary['calls']} / {spec.invocation_limit}", "",
    ]
    if spec.backend == "fake":
        lines += ["> **离线模拟**。仅用于验证流程，不能用作科研判断。", ""]
    if spec.control:
        lines += [f"对照运行 {spec.control.run_id} 共用 {spec.control.reference_calls} 次调用。"
                  "本次独立构思，后续任务只接收自己的前一版草稿和同一范围内的材料。", ""]
    if spec.steering and not baseline:
        lines += [f"基于前次研究 [{spec.steering.run_id}](steering.json) 的反馈。所选候选重新接受审查。", ""]
        if spec.steering.prior_goal != spec.inputs.question.statement:
            lines += [f"本次已更新目标。原目标为 {plain(spec.steering.prior_goal)}", ""]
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
    if spec.scientist:
        lines += ["[研究者原始输入](scientist.json)", "",
                  f"- 约束　{items(spec.scientist.constraints)}",
                  f"- 评价偏好　{items(spec.scientist.criteria)}",
                  f"- 补充意见　{items(spec.scientist.feedback)}", ""]
    if plan := summary.get("research_plan"):
        lines += ["## [研究计划](research-plan.json)", "", plain(plan["objective"]), "",
                  f"- 评价标准　{items(list(plan['criteria'].values()))}",
                  f"- 约束　{items(plan['constraints'])}",
                  f"- 偏好　{items(plan['preferences'])}",
                  f"- 探索方向　{items(plan['focus_areas'])}",
                  f"- 拟检索　{items(plan['search_queries'])}",
                  f"- 待确认　{items(plan['open_questions'])}", ""]
        if plan["safety_concerns"]:
            lines += [f"> 待处理的风险　{items(plan['safety_concerns'])}", ""]
        if plan["require_novelty"]:
            lines += ["> 研究者要求新颖性。只有详审给出有来源的差异依据才可晋级。", ""]
    if summary["retrievals"]:
        lines += ["## 本地文献检索", "", "仅列出已授权文献库的命中。片段匹配不能证明主张成立。", ""]
        for search in summary["retrievals"]:
            lines += [f"- [{search['stage']}](search/{search['stage']}.json) · {len(search['passages'])} 段正文"]
        lines.append("")
    if overview := summary.get("overview"):
        lines += ["## [研究综述](overview.json)", "", plain(overview["synthesis"]), ""]
        if overview["directions"]:
            lines += ["以下检验均为建议。候选按相对排序展示，尚未经实验验证。", ""]
        if overview["unjudged"]:
            lines += [f"> {items(overview['unjudged'])} 尚无有效裁决，初始分不能说明优劣。", ""]
        if overview["abstentions"]:
            lines += [f"> 有 {len(overview['abstentions'])} 场比较弃权，详见 {items(overview['abstentions'])}。", ""]
        pool = {h["id"]: h for h in summary["hypotheses"]}
        for d in overview["directions"]:
            key = d["hypothesis_id"]
            refs = "、".join(f"[{rid}](reviews/{rid}.json)" for rid in d["review_ids"])
            lines += [f"### {key} · {plain(pool[key]['statement'])}", "",
                      plain(d["rationale"]), "",
                      f"- 竞争解释　{plain(d['competing_explanation'])}",
                      f"- 建议检验　{plain(d['proposed_test'])}",
                      f"- 反证条件　{plain(d['falsifier'])}",
                      f"- 不确定性　{items(d['uncertainties'])}",
                      f"- 证据　{items(d['evidence_ids'])}。审查　{refs}",
                      f"- 建议请具备「{plain(d['expertise'])}」专长的研究者复核　{plain(d['review_question'])}"]
            for lead in d["research_contacts"]:
                authors = items(lead["authors"][:3]) + (" 等" if len(lead["authors"]) > 3 else "")
                lines += [f"- 可向相关论文作者咨询（仅据题录，需核实专长与利益冲突）　{authors}，"
                          f"《{plain(lead['title'])}》 · {plain(lead['source'])} · {lead['passage_id']}。"
                          f"{plain(lead['basis'])}"]
            lines.append("")
        lines += [f"待解决的问题　{items(overview['open_questions'])}", "",
                  f"后续检索建议　{items(overview['next_searches'])}", ""]
    if summary.get("stop"):
        lines += [plain(summary["stop"]), ""]
    if summary.get("skipped_matches"):
        skipped = items([m["id"] for m in summary["skipped_matches"]])
        lines += [f"> **排名不完整**。已跳过失败比较 {skipped}，没有据此更新分数。", ""]
    if summary.get("schedules"):
        lines += ["## 调度与锦标赛", "", "相似关系仅为审查提示。质疑与答辩不计分，仅裁决更新 Elo。", ""]
        for state in summary["memory"]:
            lines += [f'- [第 {state["round"]} 轮状态](memory/r{state["round"]}.json) · '
                      f'{state["hypotheses"]} 项候选 · {state["matches"]} 场比较 · {state["decision"]}']
        for plan in summary["schedules"]:
            step = plan["round"]
            lines += [f'- [第 {step} 轮配对](schedule/r{step}.json) · 可用调用 {plan["available_calls"]} · '
                      f'预留 {plan["reserve"]} · 剩余 {plan["remaining_calls"]} · 辩论 {plan["debate"]}']
        for graph in summary.get("graphs", []):
            step = graph["round"]
            lines += [f'- [第 {step} 轮机制与预测](graph/r{step}.json) · {len(graph["links"])} 条近邻关联 · '
                      f'{len(graph["similarities"])} 对新增文本比较 · {len(graph["clusters"])} 个簇']
        for rec in summary.get("debates", []):
            lines += [f'- [{rec["candidate_a"]} 与 {rec["candidate_b"]} 的质疑和答辩]'
                      f'(debates/r{rec["round"]}.json) · 排名前列的候选 · 裁决任务 {rec["judge"]}']
        lines += [""]
    lines += ranking_lines(summary)
    if "hypotheses" in summary:
        lines += candidate_lines(summary)
    if baseline:
        lines += ["## 单智能体自查记录", "", "只展示末版候选。所有草稿均保留，未安排独立审查或锦标赛。", ""]
        for draft in summary["drafts"]:
            task, attempt = draft["task_id"], draft["attempt"]
            lines += [f"- [{task}](tasks/{task}/{attempt}/response.json) · {plain(draft['review_notes'])}"]
    else:
        lines += ["## 程序决策", ""]
    for entry in summary["decisions"]:
        lines += [f"- {entry['target_id']} **{OUTCOMES[entry['outcome']]}**。{plain(entry['rationale'])}"]
    for selection in summary.get("selections", []):
        parents = items(selection["parent_ids"]) if selection["parent_ids"] else "独立新方向"
        strategy = selection["strategy"]
        lines += [f"- 第 {selection['round']} 轮选择 {parents}（{strategy}）。{selection['reason']}。"]
    if summary.get("meta_reviews"):
        lines += ["", "## 跨轮反馈", "", "采纳情况由修订者声明，需对照后续独立复审。", ""]
        for meta in summary["meta_reviews"]:
            lines += [f'### [第 {meta["applies_to"]} 轮建议](feedback/{meta["task_id"]}.json)', ""]
            for topic in meta["opportunities"]:
                lines += [f'- 探索方向　{plain(topic["direction"])} · {items(topic["sources"])}',
                          f'  - 依据　{plain(topic["basis"])}',
                          f'  - 补检词　{plain(topic["search_query"])}']
            for row in meta["advice"]:
                lines += [f'- {row["id"]} · {items(row["sources"])} · {plain(row["issue"])}',
                          f'  - 改动　{plain(row["action"])}', f'  - 复查　{plain(row["recheck"])}']
            for batch in summary["feedback_responses"]:
                if batch["round"] == meta["applies_to"]:
                    for answer in batch["responses"]:
                        lines += [f'- [{items(batch["children"])}](feedback/{batch["task_id"]}.json) · '
                                  f'{answer["advice_id"]} · {answer["decision"]} · {plain(answer["rationale"])}']
            lines += [""]
    if not baseline and not summary["decisions"]:
        lines += ["尚无完整审查决策。"]
    lines += [""]
    if summary["reviews"]:
        lines += ["## 分层审查", ""]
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
        if entry["role"] == "full":
            lines += [f"- 新颖性　{entry['novelty']} · {plain(entry['novelty_basis'])}"]
            for hit in entry["passage_checks"]:
                page = spec.library.passages[hit["passage_id"]]
                lines += [f"- {hit['passage_id']} · {plain(page.source)} · {plain(page.locator)} · "
                          f"{hit['relation']} · {plain(hit['excerpt'])} · {plain(hit['rationale'])}"]
            for obs in entry["observations"]:
                lines += [f"- 观测 {obs['source_id']} · {plain(obs['phenomenon'])}。"
                          f"{plain(obs['comparative_explanation'])}"]
            for recheck in entry["rechecks"]:
                lines += [f"- 复查 {recheck['advice_id']} · {recheck['finding']} · {plain(recheck['rationale'])}"]
        if entry["role"] == "deep":
            for check in entry["premise_checks"]:
                title = "必要前提" if check["essential"] else "可修正前提"
                lines += [f"- {title} {check['index']}"]
                for part in check["parts"]:
                    lines += [f"  - {plain(part['claim'])} · {part['assessment']} · "
                              f"{plain(part['rationale'])} · {items(part['evidence_ids'])}"]
            lines += [f"- 推演　{items(entry['simulation'])}", f"- 可能失败的情形　{plain(entry['failure_scenario'])}"]
        lines.append("")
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
        lines += ["没有提供证据摘记。即使未命中相关材料，也不能据此断言先前工作不存在。"]
    lines += [
        "", "请人工核对引用对具体论断的支持程度、反证和数据权限，再决定是否进入实验。",
        "", "[输入及设置](run.json) · [运行记录](events.jsonl) · [结构化结果](summary.json)", "",
    ]
    return "\n".join(lines)
