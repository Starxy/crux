"""Offline, packet-bound votes. Keep automated preference and human judgement separate."""
from collections import Counter

from .config import no_secrets
from .review.contracts import digest, fields, identifier, read, require, string, write


def template(packet):
    return {"packet_hash":digest(packet), "reviewer":"", "kind":"",
            "answers":[{"id":q["id"], "choice":"", "reason":""} for q in packet["questions"]]}


def check_ballot(ballot, packet):
    no_secrets(ballot)
    fields(ballot, "packet_hash reviewer kind answers", "ballot")
    require(ballot["packet_hash"] == digest(packet), "wrong blind packet")
    reviewer = identifier(ballot["reviewer"])
    require(ballot["kind"] in ("human","automated"), "unknown reviewer kind")
    expected = {q["id"] for q in packet["questions"]}
    answers = ballot["answers"]
    require(isinstance(answers,list) and expected and len(answers) == len(expected),
            "complete each item or explicitly abstain")
    for answer in answers:
        fields(answer, "id choice reason", "answer")
        item = identifier(answer["id"])
        require(item in expected and answer["choice"] in packet["choices"], "unknown item or vote")
        expected.remove(item)
        require(len(string(answer["reason"], "reason")) <= 3000, "reason too long")
    return reviewer


def collect(root, packet, mapping, submissions=()):
    folder = root/"assessments"
    registered, incoming = {}, {}
    for path in sorted(folder.glob("*.json")):
        vote = read(path)
        name = check_ballot(vote, packet)
        require(path.stem == digest(name) and name not in registered, "duplicate or renamed ballot")
        registered[name] = vote
    for path in submissions:
        vote = read(path)
        name = check_ballot(vote, packet)
        if name in registered:
            require(vote == registered[name], "reviewer has already submitted a different ballot")
        else:
            incoming[name] = registered[name] = vote
    if incoming:
        folder.mkdir(exist_ok=True)
        for name, vote in incoming.items():
            write(folder/(digest(name)+".json"), vote)
    counts, reviewers = {}, Counter()
    for vote in registered.values():
        kind = vote["kind"]
        reviewers[kind] += 1
        for answer in vote["answers"]:
            item = mapping[answer["id"]]
            choice = answer["choice"]
            if item["kind"] == "matched":
                group = f"matched_{item['A']['budget']}"
                outcome = item[choice]["arm"] if choice in ("A","B") else choice
            else:
                lo, hi = sorted(item[x]["budget"] for x in ("A","B"))
                group = f"scaling_{item['A']['arm']}_{lo}_{hi}"
                outcome = choice
                if choice in ("A","B"):
                    outcome = "higher" if item[choice]["budget"] == hi else "lower"
            counts.setdefault(kind, {}).setdefault(group, Counter())[outcome] += 1
    return {"packet_hash":digest(packet), "reviewers":dict(reviewers), "counts":counts,
            "ballots":sorted(map(digest, registered.values()))}

def comparison_page(result):
    arms = {"team":"团队", "single":"单助手"}
    rows = ["# 计算量与独立对照", "",
            "各档共享预算上限，表中列出实际消耗。每一臂从同一运行按先后顺序截取，档位之间并不独立。",
            "依靠这些用量和内部排名无法判断科研质量。", "",
            "| 请求上限 | 方案 | 实际请求 | Token | 活动秒数 | 冻结提案 | 有效比赛 |",
            "|---:|---|---:|---:|---:|---|---:|"]
    points = {name:{p["budget"]:p for p in a["series"]} for name,a in result["arms"].items()}
    for ceiling in result["budgets"]:
        for arm,title in arms.items():
            point = points[arm].get(ceiling)
            if point is None:
                rows.append(f"| {ceiling} | {title} | — | — | — | 未到达 | — |")
                continue
            u = point["used"]
            games = point["valid"] if arm == "team" else "—"
            rows.append(f"| {ceiling} | {title} | {u['calls']} | {u['tokens']:,} | "
                        f"{u['seconds']:.1f} | {point['selected'] or '无可选提案'} | {games} |")
    rows += ["","## 停止条件",""]
    for arm,title in arms.items():
        a = result["arms"][arm]
        rows += [f"- [{title}]({arm}/report.md)　{a['phase']} · {a['stop'] or '尚未停止'}"
                 if a["phase"] not in {"ready","running"} else f"- {title}　尚未完成"]
    rows += ["","## 盲评",""]
    if result["phase"] != "completed":
        rows += ["尚未完成两臂采样。"]
    else:
        rows += [f"有 {result['questions']} 道可比题。仅向评审者提供 [匿名题包](blind.json) "
                 "和 [选票模板](ballot-template.json)。本页和映射文件保留在组织者一侧。"]
        for item in result["skipped"]:
            pair = " 与 ".join(f"{arms[c['arm']]} {c['budget']} 次上限" for c in item["conditions"])
            why = "提案完全相同" if item["reason"] == "identical_proposals" else "缺少可选提案"
            rows += ["",f"- {pair}因{why}跳过。"]
        if not result["evaluated"]:
            rows += ["","尚未收到有效选票。目前没有外部评审结论。"]
        else:
            for kind,groups in result["assessment"]["counts"].items():
                title = "人工评审" if kind == "human" else "自动评审"
                rows += ["",f"### {title} · {result['assessment']['reviewers'][kind]} 份",""]
                for key, votes in sorted(groups.items()):
                    action, *values = key.split("_")
                    if action == "matched":
                        line = (f"上限 {values[0]} 次 · 团队 {votes.get('team',0)} 票，"
                                f"单助手 {votes.get('single',0)} 票")
                    else:
                        arm,lo,hi = values
                        line = (f"{arms[arm]} · 上限 {lo} 次 {votes.get('lower',0)} 票，"
                                f"上限 {hi} 次 {votes.get('higher',0)} 票")
                    rows.append(f"- {line}，平票 {votes.get('tie',0)}，弃权 {votes.get('abstain',0)}")
    return "\n".join(rows)+"\n"
