"""Render the published metrics from an audited study or recording. No worker calls."""
import argparse
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import measure

ARMS = {"full": "完整组", "single": "单助手", "no-evolution": "去演化", "no-meta": "去元评审"}
TASKS = {"sequence": "脉冲", "mixture": "合并"}
CONTRIBUTIONS = {"parameter": "参数", "wording": "改写", "elaboration": "展开",
                 "new_mechanism": "新机制", "supplied": "研究者提供", "uncertain": "待核"}
METRICS = {"recommended_mae": "推荐 MAE", "useful_signatures": "不同方向数",
           "multiple": "至少两个方向", "recurrence": "复发比例"}


def number(value):
    if value is None:
        return "—"
    if not value:
        return "0"
    if abs(value) < 0.0001:
        return f"{value:.3g}"
    return f"{value:.4f}".rstrip("0").rstrip(".")


def score(row):
    if row["availability"] == "missing":
        return "缺测"
    result = row["recommended_mae"]
    shown = number(result) if result is not None else "未选出"
    return shown + ("（沿用）" if row["availability"] == "early" else "")


def totals(rows):
    """Every cutoff includes all earlier work. Count each trial at its last scheduled cutoff."""
    cutoff = max(r["at"] for r in rows)
    grouped = defaultdict(list)
    for item in rows:
        if item["at"] == cutoff:
            grouped[item["arm"]].append(item)
    result = {}
    for arm, final in grouped.items():
        valid = [r["recommended_mae"] for r in final if r.get("recommended_mae") is not None]
        summed = {k: sum(r[k] for r in final) for k in (
            "calls", "failed", "unmetered", "reported_tokens", "cached_input_tokens",
            "wall_seconds", "worker_seconds", "tool_receipts")}
        tools = Counter()
        for item in final:
            tools.update(item["tools"])
        result[arm] = dict(summed, total=len(final), tools=tools,
                           early=sum(r["availability"] == "early" for r in final),
                           missing=sum(r["availability"] == "missing" for r in final),
                           valid=len(valid), mae=mean(valid) if valid else None)
    return result


def pair_stat(pair):
    valid = f"{pair['valid']}/{pair['assigned']}"
    if not pair["valid"]:
        return f"{valid}　—"
    return (f"{valid}　{number(pair['mean_delta'])}　"
            f"{pair['negative']}/{pair['zero']}/{pair['positive']}")


def recurring(row):
    r = row.get("recurrence")
    if not r:
        return "缺测"
    if r["reason"]:
        return {"no initial error": "无早期超差", "no later proposal": "无后案",
                "invalid or missing early forecast": "无有效前案",
                "invalid later forecast": "后案无效"}[r["reason"]]
    note = "收到反馈" if r["received_feedback"] else "未附反馈"
    return f"{r['repeated']}/{r['initial']}（{note}）"


def render(results):
    rows = results["outcomes"]
    summary = totals(rows)
    trial_rows = defaultdict(list)
    for row in rows:
        trial_rows[row["problem"], row["repeat"], row["arm"]].append(row)
    source = "Codex CLI" if results["provider"] == "codex" else "离线拟合器"
    lines = [f"# 机制推断 v1 · {source}", "",
             "按同一题、同一重复序号配对。一次运行的三个档位共享历史。两个题目各自的重复不能充当四个独立题目。",
             "", "## 实际资源和可评范围", "",
             "| 组别 | 运行 | 沿用 | 未达 | 推荐有效 | 末档平均 MAE | 调用 | 失败或失联 | 用量未知 |",
             "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]

    def line(*values):
        lines.append("| " + " | ".join(map(str, values)) + " |")

    for arm, s in summary.items():
        line(ARMS[arm], s["total"], s["early"], s["missing"], s["valid"], number(s["mae"]),
             s["calls"], s["failed"], s["unmetered"])
    lines += ["", "平均 MAE 只覆盖该组有推荐值的运行。组间差值另按双方均可评的配对计算。",
              "", "| 组别 | 已报告 token | 其中缓存输入 | 墙钟秒 | 任务秒 | 含工具记录的回执 | 工具事件 |",
              "|---|---:|---:|---:|---:|---:|---:|"]
    for arm, s in summary.items():
        reported = s["unmetered"] < s["calls"]
        line(ARMS[arm], f"{s['reported_tokens']:,}" if reported else "—",
             f"{s['cached_input_tokens']:,}" if reported else "—",
             round(s["wall_seconds"], 1), round(s["worker_seconds"], 1),
             s["tool_receipts"], sum(s["tools"].values()) if s["tool_receipts"] else "—")
    lines += ["", "每条轨迹只计一次资源，秒数按运行求和。任务秒包括并行重叠。缺少回执的用量不补零。"
              "工具事件只能说明宿主报告了活动，不能测出嵌套调用的全部成本。",
              "", "## 每次推荐和探索范围", "",
              "| 题目与重复 | 组别 | 调用 | 6 次 | 10 次 | 22 次 | 事后最佳 | 无效/提案 | 方向数 | 同向复发 |",
              "|---|---|---:|---:|---:|---:|---:|---:|---:|---|"]
    for (task, repeat, arm), items in trial_rows.items():
        items.sort(key=lambda r: r["at"])
        last = items[-1]
        invalid = f"{last['invalid']}/{last['proposals']}" if "proposals" in last else "—"
        line(f"{TASKS[task]} {repeat}", ARMS[arm], last["calls"], *(score(item) for item in items),
             number(last.get("best_seen_mae")), invalid, last.get("useful_signatures", "—"), recurring(last))
    lines += ["", "三档均为推荐 MAE，越小越好。其后四列均取末档。沿用表示提前结束。缺测表示未取得该档样本。"
              "未选出表示没有可计分的推荐，包括排名不连通和预测无效。事后最佳不能替代推荐。",
              "", "方向数统计误差合格且不同的预测特征。同向复发只看前十次之后的第一份新提案，"
              "分母是此前出现过的不同超差项。收到反馈仅表示任务附带了共性反馈。",
              "", "## 配对结果", "",
              "每格依次为有效对数/分配对数、左减右的平均差、负/零/正的对数。"
              "MAE 和复发比例下降有利，方向数与达到两个方向的比例上升有利。"
              "恰达要求两侧都在指定档位实际冻结，排除沿用。",
              "", "| 左侧 | 右侧 | 指标 | 含提前完成 | 仅恰达 |",
              "|---|---|---|---|---|"]
    paired = defaultdict(dict)
    for item in results["comparisons"]:
        key = tuple(item["left"]), tuple(item["right"]), item["metric"]
        paired[key][item["exact_only"]] = pair_stat(item)
    for ((a, x), (b, y), metric), stats in paired.items():
        line(f"{ARMS[a]} {x}", f"{ARMS[b]} {y}", METRICS[metric], stats[False], stats[True])
    lines += ["", "## 子代相对最准确父项的误差", "",
              "按每次运行最后一个可用档位列出已冻结的亲子关系。负差值才是改善。"
              "没有形成子代或父项不可评分时，不能把差值记为零。", ""]
    count = 0
    for (task, repeat, arm), items in trial_rows.items():
        last = next((r for r in reversed(items) if r["availability"] != "missing"), {})
        for child in last.get("children", []):
            if not count:
                lines += ["| 题目与重复 | 组别 | 实际调用 | 子代 | 增量评议 | MAE | 父项 MAE | 差值 |",
                          "|---|---|---:|---|---|---:|---:|---:|"]
            count += 1
            line(f"{TASKS[task]} {repeat}", ARMS[arm], last["calls"], child["id"],
                 CONTRIBUTIONS[child["kind"]], number(child["mae"]), "、".join(map(number, child["parents"])),
                 number(child["delta_vs_best_parent"]))
    if not count:
        lines.append("没有可列出的子代。")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("source", type=Path, help="trial directory or portable .json.gz")
    parser.add_argument("--out", type=Path, help="new Markdown file (defaults to stdout)")
    args = parser.parse_args()
    content = render(measure.collect(args.source))
    if args.out:
        with args.out.open("x", encoding="utf-8", newline="\n") as out:
            out.write(content)
    else:
        sys.stdout.reconfigure(encoding="utf-8", newline="\n")
        print(content, end="")
