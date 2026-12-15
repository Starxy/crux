"""Reconcile the local record and present evidence, objections and unfinished work."""
from collections import Counter
from html import escape

from ledger import digest, require
from protocol import check_answer
from tournament import admitted, calculator, rankings


def audit(snap):
    s, calls, events = snap["state"], snap["calls"], snap["events"]
    jobs = {j["id"]: j for j in snap["jobs"]}
    dispatch = {e["data"]["call"]: e["data"] for e in events if e["kind"] == "dispatch"}
    results = {e["data"]["call"]: e["data"] for e in events if e["kind"] == "result"}
    checkpoints = {e["data"]["calls"]: e["data"]["sha256"]
                   for e in events if e["kind"] == "checkpoint"}
    require(len(calls) == s["issued"] == len(dispatch) <= s["limit"], "call count mismatch")
    require(s["captured"] == sorted(checkpoints) and len(snap["samples"]) == len(checkpoints),
            "checkpoint count mismatch")
    for n, sample in zip(s["captured"], snap["samples"]):
        require(checkpoints[n] == digest(sample) and sample["usage"]["calls"] == n
                and sample["usage"]["active"] == 0, "changed or noncausal checkpoint")
    successes, history, contexts, times = {}, [], [], []
    uses, weights = Counter(), set()
    for i, call in enumerate(calls, 1):
        job, packet = jobs[call["job"]], call["packet"]
        start = dispatch[i]
        require(call["id"] == i and start["job"] == job["id"] and start["worker"] == call["worker"]
                and start["packet_hash"] == digest(packet), "dispatch mismatch")
        require(job["role"] == packet["role"] and job["action"] == packet["action"],
                "wrong task owner")
        if "weights" in start["policy"]:
            weights.add(digest(start["policy"]["weights"]))
        version = packet["feedback_version"]
        require(version == start["feedback"], "feedback version mismatch")
        if version:
            item = s["feedback"][version - 1]
            require(item["version"] == version and item["revision"] == job["revision"]
                    and item["job"] in successes and item["result"] == packet["inputs"]["feedback"]
                    and successes[item["job"]]["result"] == item["result"], "feedback mismatch")
            uses[packet["role"]] += 1
        times.append((call["started"], 1))
        if call["ended"] is not None:
            times.append((call["ended"], -1))
            entry = results[i]
            require(entry["result_hash"] == digest(call["result"]) and entry["receipt"] == call["receipt"]
                    and entry["job"] == job["id"] and entry["status"] == call["status"],
                    "settlement mismatch")
        if call["status"] != "done":
            continue
        require(job["id"] not in successes and job["status"] == "done", "duplicate job")
        check_answer(packet, call["result"])
        successes[job["id"]] = call
        if call["receipt"].get("provider") == "codex" and call["receipt"].get("context"):
            contexts.append(call["receipt"]["context"])
    require(len(successes) == sum(j["status"] == "done" for j in jobs.values()),
            "missing successful job")
    peak = active = 0
    for _, change in sorted(times):
        active += change
        peak = max(peak, active)
    require(peak <= s["workers"], "overlapping worker count exceeds limit")
    if s.get("research"):
        replay = calculator("ranking")
        for record in [*s.get("history", []), dict(revision=s["revision"], research=s["research"])]:
            r = record["research"]
            table = rankings(r, replay)
            for key, idea in r["ideas"].items():
                require(all(k in r["ideas"] and k < key for k in idea["parents"]), "bad lineage")
                if idea["job"]:
                    require(successes[idea["job"]]["result"] == idea["proposal"], "proposal mismatch")
            for mid, match in enumerate(r["matches"], 1):
                if "record" not in match:
                    continue
                exhibits = []
                for order in ("ab", "ba"):
                    ticket = match["votes"][order]
                    call = successes[ticket["job"]]
                    job = jobs[ticket["job"]]
                    require(job["data"] == dict(order=order, match=mid) and
                            job["revision"] == record["revision"] and ticket["result"] == call["result"]
                            and match["record"][order] == call["result"]["vote"], "vote mismatch")
                    exhibits.append(call["packet"]["inputs"]["exhibits"])
                require(exhibits[0] == {"A": exhibits[1]["B"], "B": exhibits[1]["A"]},
                        "exhibits not swapped")
            children = [k for k, idea in r["ideas"].items() if idea["parents"]]
            history.append(dict(revision=record["revision"], candidates=len(r["ideas"]),
                                reviews=sum(map(len, r["reviews"].values())), edges=len(r["edges"]),
                                children=children, matches=sum("record" in m for m in r["matches"]),
                                child_matches=sum("record" in m and bool(set(m["pair"]) & set(children))
                                                  for m in r["matches"]),
                                decisions=[d["choice"] for d in r["decisions"]], standings=table))
    return dict(status=snap["status"], revisions=history, feedback_versions=len(s["feedback"]),
                feedback_dispatches=uses, distinct_weights=len(weights), peak_inflight=peak,
                successful_codex_contexts=len(set(contexts)),
                all_successes_distinct_codex=bool(successes) and len(set(contexts)) == len(successes),
                actions=Counter(c["packet"]["action"] for c in calls),
                attempts=Counter(c["status"] for c in calls),
                startup_warnings=sum((c["receipt"] or {}).get("startup_warnings", 0) for c in calls),
                worker_seconds=round(sum(c["ended"] - c["started"] for c in calls if c["ended"]), 3),
                checkpoints=[dict(calls=n, sha256=checkpoints[n]) for n in s["captured"]])


def prose(value):
    # Responses are untrusted text. Do not create links, images or HTML from them.
    text = escape(" ".join(str(value).split()), quote=False)
    for char in "\\*_`[]|":
        text = text.replace(char, "\\" + char)
    return text


def proposal_lines(p):
    lines = [prose(p["claim"]), "", f"- 机制　{prose(p['mechanism'])}",
             f"- 预测　{prose(p['prediction'])}", f"- 判别检验　{prose(p['test'])}",
             f"- 推翻条件　{prose(p['falsifier'])}", f"- 局限　{prose(p['limitations'])}"]
    for ref in p["evidence"]:
        lines.append(f"- 材料 {prose(ref['source'])}「{prose(ref['quote'])}」　{prose(ref['support'])}")
    if p["forecasts"]:
        lines.append("- 留出预测　" + "，".join(prose(f["case_id"]) + " = " + prose(f["value"])
                                         for f in p["forecasts"]))
    return lines


def report(snapshot):
    s, state = snapshot["state"], snapshot["status"]
    info = audit(snapshot)
    r = s.get("research")
    study = r["study"] if r else s["config"]["study"]
    usage = state["usage"]
    lines = ["# 研究记录", "", prose(study["goal"]), "", "比较标准　" + prose(study["criterion"]), "",
             f"状态 `{state['status']}`，第 {state['revision']} 版。已派发 {usage['calls']} / {state['limit']} 项，"
             f"峰值同时在途 {info['peak_inflight']} 项。已报告 {usage['reported_tokens']} 个 token，"
             f"有 {usage['unmetered']} 项用量未知。"]
    if not r:
        lines.extend(["", "## 单助手对照", ""])
        if s.get("baseline"):
            answer = s["baseline"][-1]
            lines.extend([prose(answer["title"]), "", *proposal_lines(answer), "", prose(answer["notebook"])])
    else:
        if not info["all_successes_distinct_codex"]:
            lines.extend(["", "部分任务缺少可区分的 Codex 上下文记录。宿主申报与同会话自审单独看待。"])
        if s["workers"] < 2:
            lines.extend(["", "本轮串行执行，没有验证并发。"])
        if r["overviews"]:
            overview = r["overviews"][-1]["result"]
            title = "研究综述" if state["status"] in ("complete", "insufficient") else "上次已完成的综述"
            lines += ["", "## " + title, "", prose(overview["conclusion"]), "",
                      "- 分歧　" + prose(overview["disagreements"]),
                      "- 局限　" + prose(overview["limitations"]),
                      "- 下一项检验　" + prose(overview["next_test"]),
                      "- 改判条件　" + prose(overview["change_if"])]
        lines += ["", "## 比较覆盖", ""]
        table = info["revisions"][-1]["standings"]
        cov = table["coverage"]
        lines.append(f"当前有效配对 {cov['scored_pairs']} / {cov['possible_pairs']}。"
                     "Elo 反映组内比较偏好，科学结论仍需证据检验。")
        for i, group in enumerate(table["groups"], 1):
            lines.append(f"- 第 {i} 组　" + "，".join(
                f"{p['id']} {p['elo']}（{p['games']} 场）" for p in group))
        if table["unrated"]:
            lines.append("- 尚无有效比较　" + "，".join(table["unrated"]))
        for m in r["matches"]:
            outcome = m.get("outcome", {}).get("status", "pending")
            lines.append(f"- {m['id']}　{' / '.join(m['pair'])}　{outcome}")
        lines += ["", "## 候选与反例", ""]
        _, aliases = admitted(r)
        for key, idea in r["ideas"].items():
            p = idea["proposal"]
            lines += [f"### {key}　{prose(p['title'])}", "", *proposal_lines(p)]
            if idea["parents"]:
                lines.append("- 父项　" + "，".join(idea["parents"]) + "。修订　" + prose(p["change"]))
            if key in aliases:
                lines.append("- 同义代表　" + aliases[key])
            for row in r["reviews"].get(key, []):
                v = row["result"]
                lines.append(f"- 审查 `{v['verdict']}`　{prose(v['objection'])}。{prose(v['change_if'])}")
            lines.append("")
        if s["feedback"]:
            lines += ["## 反馈与后续行动", ""]
            for item in s["feedback"]:
                if item["revision"] == s["revision"]:
                    lines.append(f"- 反馈 {item['version']}　" + prose(item["result"]["review_check"]))
            for d in r["decisions"]:
                lines.append(f"- `{d['choice']}`　" + prose(d["reason"]))
    if state["pending"]:
        lines += ["", "## 未完成任务", ""]
        lines.extend(f"- {j['id']}　{j['name']}　{j['status']}" for j in state["pending"])
    return "\n".join(lines).rstrip() + "\n"
