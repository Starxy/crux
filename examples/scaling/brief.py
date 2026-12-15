"""Reconstruct the researcher's view from recorded answers, without opening the held-out values."""
import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import matrix
import recording
from predictions import contrasts
from report import prose, report


def render(source, trial=None):
    plan, load = recording.source(source)
    design = matrix.locked()
    records = {matrix.label(key): snap for key, snap in recording.trials(design, plan, load)}
    source_kind = "真实模型" if plan["provider"] == "codex" else "离线拟合器"
    if trial is not None:
        if trial not in records:
            raise ValueError("unknown trial")
        return (f"> {source_kind} · {trial} · 现版从原记录重建。预测对照为事后分析。\n\n"
                + report(records[trial], brief=True))

    lines = ["# 没有组首时还能检验什么", "",
             f"{source_kind}的团队记录，只用每次研究最后保存的合格版本。"
             "下表为事后重算，未打开留出答案，不参与预定评分。单助手每次只交一份当前方案，未列入表中。",
             "", "| 题目、重复和条件 | 状态 | 合格版本 | 不同预测序列 | 共同预测 | 区分最多预测对的条件 | 可区分对数 / 总对数 |",
             "|---|---|---:|---:|---|---|---:|"]
    for label, snap in records.items():
        if snap["state"]["config"]["mode"] == "single":
            continue
        status = snap["status"]["status"]
        data = contrasts(snap["state"]["research"])
        row = [label, status]
        if data and data["profiles"]:
            shared = "，".join(f"{prose(k)} = {prose(v)}" for k, v in data["shared"].items())
            best = data["most_separating"]
            count = data["differences"][best[0]]["separated_pairs"] if best else 0
            row.extend([len(data["eligible"]), len(data["profiles"]), shared or "无",
                        prose("、".join(best)) or "无", f"{count} / {data['pairs']}" if best else "—"])
        else:
            row.extend(["—"] * 5)
        lines.append("| " + " | ".join(map(str, row)) + " |")
    lines += ["", "数值相同的整套预测只计一次，保留各个机制。每个条件下逐对比较这些序列的预测值，"
              "列出不同值对应的对数最多的全部条件。横线表示未形成可比的预测对。"
              "各题的条件编号分别对应各自题面。",
              "", "差值实际能否检出还取决于单位、测量分辨率、误差和成本。"
              "这张表不判断机制优劣，也不能代替独立观测。封存条件只能按原方案揭晓。"]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("source", type=Path, help="trial directory or portable .json.gz")
    parser.add_argument("--trial", help="one trial label for a detailed brief, e.g. sequence-1-full")
    parser.add_argument("--out", type=Path, help="new Markdown file, default stdout")
    args = parser.parse_args()
    content = render(args.source, args.trial)
    if args.out:
        with args.out.open("x", encoding="utf-8", newline="\n") as out:
            out.write(content)
    else:
        sys.stdout.reconfigure(encoding="utf-8", newline="\n")
        print(content, end="")
