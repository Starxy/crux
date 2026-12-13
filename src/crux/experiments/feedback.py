"""Expose development outcomes, never individual holdout labels or test scores."""

from .session import Session


def feedback(session: Session) -> str:
    case = session.case
    lines = [
        "# 数值实验反馈", "",
        f"冻结协议 {case.identity}，记录校验值 {session.previous}。",
        f'候选 {case.plan.hypothesis_id}，来源 {case.spec.backend}，授权类型 {session.approval["kind"]}。',
        f'划分哈希 {case.locked["sha256"]["splits"]}，种子 {case.plan.seeds}。',
        "仅反映该冻结数值试验。执行失败不能证伪假设，筛选结果不能证明科研贡献。",
    ]
    if case.spec.backend == "fake":
        lines.append("本次使用模拟构思，仅供程序验收。")
    for name, result in session.results.items():
        lines += ["", f'## {name} · {result["outcome"]}']
        if name in {"baseline", "screen"}:
            for i, row in enumerate(session.trials[name]):
                detail = f'MAE {row["mae"]}' if row["status"] == "ok" else row["status"]
                lines.append(f'- {name}/trials.json[{i}] · {row["space"]} · k={row["k"]} · '
                             f'种子 {row["seed"]} · {detail}')
            for method in result.get("methods", []):
                lines.append(f'- {method["space"]} · k={method["k"]} · {method["decision"]}')
        else:
            lines.append("最终数据已用于独立评价。不得用其反馈调参，再次研究需另设未见数据和审批。")
    return "\n".join(lines) + "\n"
