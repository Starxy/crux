"""Render only verified numbers and citations. Keep author interpretations separate."""

from ..workflow.report import plain
from .session import Session

OUTCOMES = {
    "attributed_within_protocol": "在本协议内，加入第二坐标的收益达到事先约定的阈值。",
    "not_attributed": "现有对照无法把观察到的差异归因于第二坐标。",
    "refuted": "候选在本次对照中未降低原基线的误差。",
    "insufficient_evidence": "并非所有约定的比较都达到阈值，现有证据不足。",
}
SELECTION = {"comparison_only": "对照备选", "tuned_control": "调参对照", "promoted": "进入最终评价",
             "lower_priority": "达标但未入选", "refuted": "未改善", "insufficient_evidence": "证据不足"}


def manuscript(session: Session, record: dict, version: int, notes: list[dict]) -> bytes:
    case = session.case
    plan, split, rules = case.plan, case.split, case.rules
    conclusion = record["conclusion"]
    method, metric = record["method"], record["metric"]
    control_k, candidate_k = method["control_k"], method["candidate_k"]
    paired = {(r["space"], r["k"], r["seed"]): r["mae"] for r in metric["paired"]}

    def mean(space, k):
        return sum(paired[space, k, s] for s in plan.seeds) / len(plan.seeds)

    status = OUTCOMES[conclusion["outcome"]]
    candidate_mean = mean("xz", candidate_k)
    tuned_mean = mean("x", control_k)
    lines = [
        "# 第二坐标对近邻预测误差的影响", "",
        f'> 本地研究草稿 v{version:03d} · 构思后端 {case.spec.backend} · '
        f'执行类型 {session.approval["kind"]}。模拟评审不代表外部审稿或录用。', "",
    ]
    if session.approval["kind"] == "fixture":
        lines += ["> **合成样例**。标签按 x + z 构造。第二坐标已参与数据生成，"
                  "这里的测量只用于检验程序。", ""]
    elif case.spec.backend == "fake":
        lines += ["> 使用了模拟候选，实际测量仅用于验证该数值协议。", ""]
    lines += [
        "## 摘要", "",
        f"在同样的邻居数选择范围和 {len(split.test)} 项留出样本上，单坐标调参对照的平均绝对误差"
        f"为 {tuned_mean:.8g}，双坐标候选为 {candidate_mean:.8g}。{status}", "",
        "## 研究问题与材料", "", plain(case.spec.inputs.question.statement), "",
    ]
    for item in record["citations"]:
        lines += [f'- {item["id"]} · {plain(item["claim"])} 适用范围为 {plain(item["scope"])}。']
    if not record["citations"]:
        lines += ["本稿没有通过核查的外部文献引文，不判断新颖性。"]
    lines += [
        "", "## 方法", "",
        f"以 {len(rules.subset_train)} 条训练记录和 {len(rules.subset_validation)} 条验证记录筛选。"
        f"邻居数候选为 {'、'.join(map(str, rules.neighbors))}，两种方法使用相同的种子。"
        "按坐标平方距离取最近邻，等距时按种子与训练编号的 SHA256 排序，按邻居标签的算术平均给出预测。", "",
        f"用平均绝对误差（MAE）选定单坐标对照，越小越好。同分时优先较小的邻居数。双坐标方法须在"
        f"每个种子下比原基线和调参对照至少各降低 {rules.min_gain:g}，再择优选定一组参数。"
        f"锁定后合并训练和验证的 {len(split.train)+len(split.validation)} 条记录拟合，"
        "在留出集上评价并按相同配置复跑。", "",
        "## 子集选择", "", "| 输入 | 邻居数 | 平均 MAE | 选择记录 |", "|---|---:|---:|---|",
    ]
    for row in session.results["screen"]["methods"]:
        lines.append(f'| {row["space"]} | {row["k"]} | {row["mean"]:.8g} | {SELECTION[row["decision"]]} |')
    lines += [
        "", "## 最终结果与消融", "",
        f"| 种子 | 基线 x，k={rules.baseline_k} | 调参 x，k={control_k} | 候选 xz，k={candidate_k} | "
        f"移除 z，k={candidate_k} |", "|---:|---:|---:|---:|---:|",
    ]
    for seed in plan.seeds:
        lines.append(f'| {seed} | {paired["x", rules.baseline_k, seed]:.8g} | '
                     f'{paired["x", control_k, seed]:.8g} | {paired["xz", candidate_k, seed]:.8g} | '
                     f'{paired["x", candidate_k, seed]:.8g} |')
    lines += [
        "", "同一配置如兼任多个对照只运行一次。按表中种子顺序，只调整邻居数带来的误差下降为 "
        + "、".join(f"{n:g}" for n in conclusion["tuning_only"]) + "。固定候选邻居数后，移除 z 的误差变化为 "
        + "、".join(f"{n:g}" for n in conclusion["remove_z_cost"]) + "。", "",
        f'另行复跑 {conclusion["rerun_trials"]} 次，以独立计算方法复核 '
        f'{conclusion["recomputed_trials"]} 条试验记录。{status}', "",
        "## 局限", "",
        "结果取决于当前划分、邻居数范围和距离定义。种子只影响等距次序，同一批记录的复跑"
        "不能作为新增独立样本。尚未检验其他数据或环境上的迁移能力。", "",
    ]
    if notes:
        lines += ["## 作者修订说明", "", "以下为解释和回应，未改变冻结结果或替代复核。", ""]
        for note in notes:
            lines += [f'- {note["id"]} · v{note["version"]:03d} · {plain(note["text"])}']
        lines.append("")
    lines += ["## 记录与出处", "",
              f'- [方法、逐种子指标与审计](claim.json) · {record["experiment_sha256"]}',
              f'- 冻结协议 {case.identity} · 候选 {plan.hypothesis_id} · 基线 {plan.baseline_commit}']
    for ref in record["citations"]:
        lines.append(f'- {ref["id"]} · {plain(ref["title"])} · {plain(ref["source"])} · {plain(ref["locator"])}')
    return ("\n".join(lines) + "\n").encode()
