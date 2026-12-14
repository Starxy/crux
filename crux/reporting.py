"""Recompute scores from final statements before exporting a human-readable study."""
from collections import Counter
from itertools import combinations
import json
import os
from pathlib import Path
import tempfile

from . import checkpoints, trace
from .evidence import attribution, citations
from .prompts import catalog, verify_render
from .proximity import CUTOFF, neighborhoods
from .providers import check
from .review.contracts import compact, digest, require
from .store import Store
from .tournament import direction, edge_id, leaders, outcome, points


def replay(state):
    ideas = state["ideas"]
    scores = {hid:1200.0 for hid,h in ideas.items() if h["elo"] is not None}
    games, wins, seen = Counter(), Counter(), set()
    statuses = Counter()
    lim = state["spec"]["limits"]
    for match in state["matches"]:
        mid = match["id"]
        require(mid not in seen, "replay: duplicate match")
        seen.add(mid)
        panel = state["comparisons"][mid]
        pair = panel["pair"]
        require(len(set(pair)) == 2 and set(pair) <= scores.keys(), "replay: inadmissible pair")
        require(match["pair"] == pair and panel["closed"], "replay: match mismatch")
        turns = lim["debate_turns"] if panel["mode"] == "ranking_debate" else 1
        ballots = []
        for index in range(2 if panel["swap"] else 1):
            log = panel["turns"][index]
            require(len(log) == turns, "replay: unfinished debate")
            side = direction(log[-1])
            order = pair if not index else pair[::-1]
            ballots.append(order[side-1] if side else None)
        require(ballots == match["votes"] == panel["votes"], "replay: inconsistent votes")
        status, winner = outcome(ballots)
        if match["status"] == "withdrawn" and any(ideas[h]["status"] == "withdrawn" for h in pair):
            status, winner = "withdrawn", None
        require(status == match["status"] and winner == match["winner"], "replay: bad verdict")
        statuses[status] += 1
        require({i:scores[i] for i in pair} == match["before"], "replay: stale score")
        if winner:
            loser = next(i for i in pair if i != winner)
            scores[winner], scores[loser] = points(scores[winner], scores[loser])
            games.update(pair)
            wins[winner] += 1
        require({i:scores[i] for i in pair} == match["after"], "replay: update mismatch")
    require(sum(statuses.values()) <= lim["max_matches"], "replay: tournament cap")
    for hid,h in ideas.items():
        require((scores.get(hid), games[hid], wins[hid]) == (h["elo"], h["games"], h["wins"]),
                "replay: ranking mismatch")
        require(games[hid] <= lim["max_matches_per_idea"], "replay: individual cap")
    return statuses


def citation_ledger(state, jobs, completed):
    """Separate original text, supplied notes and rejected spans across all stages."""
    rows, rejected, cleaned = [], [], {}
    for key, answer in completed.items():
        content = answer.get("proposal", answer)
        if "citations" not in content:
            continue
        valid = []
        passages = jobs[key]["data"].get("passages", [])
        for ref in content["citations"]:
            try:
                citations([ref], passages, historical=True)
            except ValueError:
                rejected.append({"task":key, "reference":ref})
                continue
            source = state["sources"][ref["source"]]
            span = next(p for p in passages if p["id"] == ref["source"])
            offset = span["offset"] + span["text"].index(ref["quote"])
            rows.append({"task":key, "kind":attribution(ref, source), "offset":offset,
                         "locator":source["locator"], "url":source["url"], **ref})
            valid.append(ref)
        cleaned[key] = {**content, "citations":valid}
    require(Counter(map(digest, rejected)) == Counter(map(digest, state["citation_errors"])),
            "untracked citation rejection")
    return rows, cleaned


def audit(db):
    basic = db.verify()
    s = db.state
    if "plan" not in s:
        return basic
    outcomes = replay(s)
    finished = s["phase"] == "completed"
    snapshot = Store.snapshot(db.root)
    checkpoints.verify(s, snapshot["events"])
    jobs = snapshot["jobs"]
    by_key = {j["key"]:j for j in jobs}
    used, kinds, models, errors = Counter(), Counter(), Counter(), Counter()
    completed = {}
    manifest = catalog()
    for r in snapshot["attempts"]:
        if r["status"] != "done":
            errors[r["status"]] += 1
            continue
        require(r["task"] not in completed, "duplicate completed task")
        completed[r["task"]] = r["response"]["answer"]
        if r["request"]:
            args = r["request"]
            check(args["schema"], completed[r["task"]])
            require(args["name"] == by_key[r["task"]]["kind"], "task type differs from receipt")
            require(all(verify_render(name,args["prompt"],manifest) for name in args["templates"]),
                    "paper text absent from receipt")
            used.update(args["templates"])
            kinds[args["name"]] += 1
            models[r["response"]["model"] or "unreported"] += 1
    trace.verify(s,by_key,completed,snapshot["events"])
    for j in jobs:
        for p in j["data"].get("passages", []):
            source = s["sources"][p["id"]]
            at = p["offset"]
            require(type(at) is int and at >= 0 and
                    {**source, "offset":at, "text":source["text"][at:at+len(p["text"])]} == p,
                    "source passage changed")
        if finished:
            require(j["status"] == "done", "unfinished queue")
    expected = {edge_id(a,b) for a,b in combinations(s["ideas"],2)}
    require(s["edges"].keys() <= expected, "unknown graph edge")
    for key, row in s["edges"].items():
        require(0 <= row["score"] <= 100 and row["task"] in completed, "graph result missing")
    if finished and s["spec"]["mode"] == "team":
        require(expected == set(s["edges"]), "incomplete graph")
        require(not s.get("waiting_searches"), "unfinished search")
        require(len(s["slots"]) == len(s["ideas"]), "unresolved proposal")
        require(s["overviews"] and s["overviews"][-1]["final"] and
                s["overviews"][-1]["ids"] == leaders(s["ideas"],10), "wrong finalists")
        require(len(s["matches"]) == len(s["comparisons"]), "open match")
    ledger, cleaned = citation_ledger(s, by_key, completed)
    kinds_of_quote = Counter(row["kind"] for row in ledger)
    if s["spec"]["mode"] == "single":
        require(not (s["matches"] or s["ideas"] or s["comparisons"] or s["feedback"]),
                "baseline contamination")
        require(len(s["notebook"]) == kinds["single_revision"], "missing notebook records")
        for index, item in enumerate(s["notebook"], 1):
            key = f"single_revision:{index}"
            require(item == {**completed[key], "proposal":cleaned[key]}, "changed baseline draft")
        if finished:
            require(s["notebook"] and s["used"]["calls"] == db.limits()["max_calls"],
                    "premature baseline completion")
    for idx, overview in enumerate(s["overviews"], 1):
        key = f"overview:{idx}"
        require(overview["answer"] == cleaned.get(key), "changed overview")
        options = {v["id"]:v for v in by_key[key]["data"].get("authors", [])}
        contacts = [{**options[c["id"]], "reason":c["reason"]}
                    for c in overview["answer"].get("contacts", [])]
        require(overview.get("contacts", []) == contacts and
                all(c["author"] in s["sources"][c["source"]].get("authors", []) for c in contacts),
                "unverified author")
    for hid,h in s["ideas"].items():
        require(all(s["ideas"][i]["created"] < h["created"] for i in h["parents"]),
                "broken lineage")
        require(h["parents"] == s["slots"][hid]["parents"], "parent mismatch")
        source_key = next((j["key"] for j in jobs if j["data"].get("hid")==hid
                           and j["key"] in completed and ("hypothesis" in completed[j["key"]]
                           or "proposal" in completed[j["key"]])), None)
        require(source_key, "missing proposal receipt")
        require(cleaned.get(source_key) == h["body"], "mutated version")
        slot = s["slots"][hid]
        if "reading" in slot:
            require(cleaned.get(f"read:{hid}") == slot["reading"], "changed reading")
        log = s["reviews"][hid]
        for r in log:
            if r["kind"] == "expert_review":
                continue
            if r["kind"] == "evidence_review":
                items = by_key[r["key"]]["data"]["claims"]
                require(r["claims"] == {c["id"]:c["citation"] for c in items},
                        "changed citation checks")
            key = r["key"]
            require(key in completed and r["answer"] == cleaned.get(key, completed[key]),
                    "missing or changed review")
        if h["elo"] is not None:
            types = Counter(r["kind"] for r in log)
            require({"screen","full","simulation","decompose"} <= types.keys()
                    and types["verify"] == h["checks_required"]
                    and types["evidence_review"] == int(h.get("evidence_review_required",False))
                    and types["observation"] == h["observations_required"]
                    and f"admit:{hid}" in completed, "incomplete review")
    return {**basic, "edges":len(s["edges"]), "expected_edges":len(expected),
            "traceable_citations":len(ledger)-kinds_of_quote["commentary"],
            "by_access":dict(kinds_of_quote), "citation_ledger_hash":digest(ledger),
            "discarded_citations":len(s["citation_errors"]),
            "scored":outcomes["scored"], "outcomes":dict(outcomes), "actions":dict(kinds),
            "attempt_issues":dict(errors), "templates":dict(used), "reported_models":dict(models),
            "unused_note9":[k for k,r in manifest.items() if r["note"].startswith("9.") and k not in used],
            "never_played":[i for i,h in s["ideas"].items() if h["elo"] is not None and not h["games"]]}


def save(path, text):
    path = Path(path)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="\n",
                                     dir=path.parent, delete=False) as f:
        f.write(text)
    os.replace(f.name, path)


def _safe(text):
    return str(text).replace("|", "／").replace("\n"," ").replace("\r"," ").replace(
        "<","&lt;").replace("](","] (")


LABELS = {
    "literature":"文献探索", "debate":"专家讨论", "assumptions":"前提拆解", "expand":"方向扩展",
    "feasibility":"改善可行性", "out_of_box":"跨思路类比", "grounding":"补充依据",
    "inspiration":"借鉴", "combine":"组合", "simplify":"简化", "expert":"研究者提案",
    "active":"已入赛", "screening":"初审中", "reviewing":"审查中", "reviewed":"待入赛",
    "withdrawn":"撤出", "rejected":"未通过", "duplicate":"重复版本",
    "traceable":"摘引可定位", "model_checked":"模型核对一致", "insufficient":"依据不足",
    "contradicted":"事实性矛盾", "consistent":"关系一致", "opposite":"关系相反",
    "pairwise":"直接比较", "ranking_debate":"多轮辩论", "disputed":"换序分歧，未计分",
    "invalid":"裁决无效，未计分", "scored":"已计分", "full":"完整评审", "recurrent":"复审",
    "expert_review":"研究者意见", "support":"支持", "contradict":"反驳", "context":"背景",
    "unclear":"关系未明", "plausible":"可能成立", "unknown":"未确定", "false":"不成立",
    "neutral":"中性", "already explained":"已有解释", "missing piece":"潜在新解释",
    "disproved":"观测反驳", "other explanations more likely":"其他解释更可信",
}


def label(value):
    return LABELS.get(value,value)


def cite(s, ref):
    kind = attribution(ref, s["sources"][ref["source"]])
    credit = {"commentary":"编者注，不能算作原文", "provided":"提供者材料",
             "abstract":"摘要", "excerpt":"摘录", "full_text":"正文"}[kind]
    return (f"- [{ref['source']}] {credit} · {label(ref['relation'])} · "
            f"{_safe(ref['claim'])} · “{_safe(ref['quote'])}”")


def markdown(s, verification):
    cfg, cost = s["spec"], s["used"]
    rows = ["# Crux · 研究记录", "", _safe(cfg["goal"]), "",
            f"运行状态 `{s['phase']}` · 结束原因 `{s['stop']}` · 通道 `{cfg['provider']}`",
            f"已使用 {cost['calls']} 次模型请求，账本计入 {cost['tokens']:,} Token，运行 {cost['seconds']:.1f} 秒。",
            "", "**科研结论待验证。** 以下提案与审查来自模型或研究者输入。分数仅用于选择后续工作。"]
    ranked = leaders(s.get("ideas",{}))
    if ranked:
        leader = s["ideas"][ranked[0]]
        rows += ["",f"当前第一为 **{leader['id']} · {_safe(leader['body']['title'])}**。"
                 f"参加 {leader['games']} 场有效比较，证据状态为{label(leader.get('evidence','未核查'))}。"]
        if leader["games"] == 1:
            rows.append("首选只打过一场有效比赛，名次可能随对手和顺序变化。")
        rows += ["",f"**可以推翻它的结果**　{_safe(leader['body']['falsifier'])}"]
    if verification["usage"]["estimated_requests"]:
        n = verification["usage"]["estimated_requests"]
        amount = verification["usage"]["estimated_tokens"]
        rows += ["", f"其中 {n} 次请求缺少完整用量回执，按预留量计入 {amount:,} Token。"]
    if s.get("extensions"):
        rows += ["", "研究者调高过以下上限，保留原有用量。"]
        rows.extend(f"- {key}　{cfg['limits'][key]} → {v}" for key,v in s["extensions"].items())
    if s.get("shortfall"):
        missing = "、".join(f"{i} 缺 {n} 场" for i,n in s["shortfall"].items())
        rows += ["", f"**比较覆盖不足**　{missing}。此处只报告已有记录，结论仍待复核。"]
    if s.get("notebook"):
        draft = s["notebook"][-1]
        body = draft["proposal"]
        rows.extend(["", "## 单助手的当前提案", "", _safe(body["title"]), ""])
        for title,key in [("假设","hypothesis"),("机制","mechanism"),("预测","prediction"),("检验","test"),
                          ("基线","baseline"),("推翻条件","falsifier"),("局限","limitations")]:
            rows.append(f"- **{title}**　{_safe(body[key])}")
        rows += [cite(s, ref) for ref in body["citations"]]
        rows += ["", f"自审意见　{_safe(draft['critique'])}", "", f"下一步　{_safe(draft['next_action'])}"]
    if s.get("overviews"):
        record = s["overviews"][-1]
        note = record["answer"]
        rows.extend(["", "## "+("研究综述" if record["final"] else "阶段性综述"), "",
                     _safe(note["summary"])])
        for title, key in [("研究方向","directions"),("优先检验","next_tests"),("局限","limitations")]:
            rows.extend(["", f"### {title}", ""])
            rows += ["- "+_safe(x) for x in note[key]]
        for ref in note["citations"]:
            rows.append(cite(s, ref))
        if record["final"]:
            rows += ["", "### 可考虑的文献作者", ""]
            if record.get("contacts"):
                rows.append("按已引用论文的署名列出。请核实研究专长和利益冲突，尚未联系任何人。")
                for c in record["contacts"]:
                    rows.append(f"- {_safe(c['author'])} [{c['source']}] · {_safe(c['reason'])}")
            else:
                rows.append("本轮没有可由已审文献追溯的作者建议。")
    if s.get("ideas"):
        rows.extend(["", "## 候选与比赛", "",
                     "只给已参赛且仍有效的假设排序。其他版本在下方保留。", "",
                     "| 名次 | 候选 | 生成方法 | 证据状态 | 有效场次 | 胜场 | Elo |",
                     "|---:|---|---|---|---:|---:|---:|"])
        for i,hid in enumerate(leaders(s["ideas"]), 1):
            h = s["ideas"][hid]
            rows.append(f"| {i} | {hid} · {_safe(h['body']['title'])} | {label(h['method'])} | "
                        f"{label(h.get('evidence','未核查'))} | "
                        f"{h['games']} | {h['wins']} | {h['elo']:.2f} |")
        rows += ["","### 逐场记录","","| 场次 | 对阵 | 模式 | 判决 | 结果 |","|---|---|---|---|---|"]
        for m in s["matches"]:
            rows.append(f"| {m['id']} | {' / '.join(m['pair'])} | {label(m['mode'])} | "
                        f"{' / '.join(i or '无效' for i in m['votes'])} | {label(m['status'])} |")
        if s["decisions"]:
            rows += ["","### 调度决定",""]
            for d in s["decisions"]:
                slots = [(hid,item) for hid,item in s["slots"].items()
                         if item["epoch"] == d["epoch"] and item["origin"] != "scientist"]
                for hid,slot in slots:
                    action = "新子代" if slot["parents"] else "新提案"
                    rows.append(f"- 第 {d['at_match']} 场后 · {action} {hid} · {label(slot['method'])}"
                                f"。{_safe(d['reason'])} {_safe(d['focus'])}")
        rows += ["","### 相关思路","",
                 f"按目标下的语义相似度分组，组内每一对均达到 {CUTOFF}/100。"
                 "分组用于浏览，保留所有不同版本。", ""]
        for i, group in enumerate(neighborhoods(s["ideas"],s["edges"]),1):
            rep = s["ideas"][group[0]]["body"]
            rows.append(f"- {i} · {', '.join(group)} · {_safe(rep['title'])}")
        rows.append("")
        rows.append("各条边的分数与理由见 [graph.json](graph.json)。")
        rows.extend(["", "## 版本、证据与反例"])
        for hid,h in s["ideas"].items():
            b = h["body"]
            parents = ", ".join(h["parents"]) or "无"
            rows += ["",f"### {hid} · {_safe(b['title'])}", "",
                     f"来源 {label(h['method'])} · 父版本 {parents} · 状态 {label(h['status'])} "
                     f"{h.get('reason','')}", ""]
            for name,k in (("假设","hypothesis"),("机制","mechanism"),("预测","prediction"),("检验","test"),
                           ("基线","baseline"),("推翻条件","falsifier"),("局限","limitations")):
                rows.append(f"- **{name}**　{_safe(b[k])}")
            for ref in b["citations"]:
                rows.append(cite(s, ref))
            for r in s["reviews"][hid]:
                a = r["answer"]
                if r["kind"] in {"full", "recurrent", "expert_review"}:
                    rows.append(f"- **{label(r['kind'])}**　{_safe(a['critique'])}")
                    rows.extend(f"  - {_safe(x)}" for x in a.get("objections",[]))
                if r["kind"] == "evidence_review":
                    for check in a["checks"]:
                        ref = r["claims"][check["id"]]
                        rows.append(f"- 独立核对 [{ref['source']}] {_safe(ref['claim'])} · "
                                    f"{label(check['verdict'])} · {_safe(check['reason'])}")
                if r["kind"] == "verify":
                    rows.append(f"- 前提 {_safe(r['claim'])} · {label(a['verdict'])} · {_safe(a['reason'])}")
                if r["kind"] == "observation":
                    rows.append(f"- 观测判断 {label(a['conclusion'])} · {_safe(a['analysis'])}")
                if r["kind"] == "simulation":
                    rows.append(f"- 失败路径 {_safe(a['failure'])} · {_safe(a['mitigation'])}")
    if s.get("feedback"):
        rows += ["", "## 跨轮反馈"]
        for v in s["feedback"]:
            rows += ["", f"### 第 {v['version']} 次 · 已结束 {v['at_match']} 场", ""]
            rows += [f"- {_safe(a)}" for a in v["actions"]]
    if s.get("expert"):
        rows += ["", "## 研究者参与", ""]
        for row in s["expert"]:
            rows.append(f"- 第 {row['after_match']} 场后 · {row['action']} {row.get('id','')} · "
                        f"{_safe(row['text'])}")
    if s.get("sources"):
        rows += ["","## 来源","","摘录或摘要只支持其实际表述，不能替代全文核查。"
                 "逐项位置见 [citations.json](citations.json)。",""]
        for key,item in s["sources"].items():
            rows.append(f"- **{_safe(key)}**　{_safe(item['title'])} · {item['access']} · "
                        f"{_safe(item['locator'])} · {_safe(item['url'])}")
    if verification.get("by_access",{}).get("commentary"):
        n = verification["by_access"]["commentary"]
        rows += ["",f"**旧材料说明**　运行中有 {n} 次匹配到编者注，已单列，均不算作原文。"]
    rows += ["","## 完整性检查", "",f"有效比赛 {verification.get('scored',0)} 场。"
             f"语义边 {verification.get('edges',0)}/{verification.get('expected_edges',0)}。"
             f"隔离未匹配的摘引 {verification.get('discarded_citations',0)} 条。",
             "", f"事件链末端 `{verification['head']}`。完整记录见同目录的 audit.json 和 study.json。"]
    return "\n".join(rows).rstrip()+"\n"


def publish(db):
    report = audit(db)
    if "plan" in db.state:
        snap = Store.snapshot(db.root)
        ledger, _ = citation_ledger(db.state, {j["key"]:j for j in snap["jobs"]},
            {r["task"]:r["response"]["answer"] for r in snap["attempts"] if r["status"] == "done"})
        save(db.root/"citations.json", json.dumps(ledger, ensure_ascii=False, indent=2)+"\n")
        s = db.state
        if s["spec"]["mode"] == "team":
            graph = {"cutoff":CUTOFF, "groups":neighborhoods(s["ideas"],s["edges"]),
                     "nodes":{k:{"title":v["body"]["title"],"parents":v["parents"],"status":v["status"]}
                              for k,v in s["ideas"].items()}, "edges":s["edges"]}
            save(db.root/"graph.json", json.dumps(graph, ensure_ascii=False, indent=2)+"\n")
    save(db.root/"audit.json", json.dumps(report, ensure_ascii=False, indent=2)+"\n")
    save(db.root/"study.json", json.dumps(db.state, ensure_ascii=False, indent=2)+"\n")
    save(db.root/"report.md", markdown(db.state, report))
    return report
