"""Reconcile the local record and present evidence, objections and unfinished work."""
from collections import Counter
from html import escape

from evidence import (SUBJECTS, TASK_TYPES, audit_evidence, blocked_by, carry_checks, premise_effect,
                      source_coverage, task_type)
from ledger import digest, require, state_hash
from memory import OVERVIEW_FIELDS, quarantined
from outcomes import research_stats
from predictions import contrasts
from protocol import check_answer
from tournament import admitted, ballot, calculator, new_basis, rankings


def evolution_trace(r, decision, key, successes):
    """Join the choice at dispatch to the child's own reviews and actual competitions."""
    idea = r["ideas"][key]
    call = successes[idea["job"]]
    inputs = call["packet"]["inputs"]
    parents = idea["parents"]
    selection = inputs.get("selection")
    if selection:
        origin = successes[decision["job"]]
        leaders = origin["packet"]["inputs"]["progress"]["leader_history"]
        require(selection["job"] == decision["job"] and origin["ended"] <= call["started"]
                and decision["reason"] == selection["reason"] == origin["result"]["reason"]
                and selection["leaders"] == {k: leaders[k] for k in parents if k in leaders}
                and inputs["parents"] == {k: r["ideas"][k]["proposal"] for k in parents},
                "changed parent selection")
    changes = {k: [f for f in ("mechanism", "prediction", "test", "falsifier", "forecasts", "evidence")
                   if idea["proposal"][f] != r["ideas"][k]["proposal"][f]] for k in parents}
    reviews = []
    for row in r["reviews"].get(key, []):
        review = successes[row["job"]]
        contexts = [task["receipt"].get("context") for task in (call, review)]
        identity = "unknown" if not all(contexts) else (
            "shared" if contexts[0] == contexts[1] else "reported_separate")
        reviews.append(dict(job=row["job"], method=row["method"], contexts=identity,
                            verdict=row["result"]["verdict"]))
    matches = [dict(id=m["id"], pair=m["pair"], status=m.get("outcome", {}).get("status", "pending"),
                    winner=m.get("outcome", {}).get("winner")) for m in r["matches"] if key in m["pair"]]
    return dict(selection=selection, parents=parents, focus=inputs["focus"], change=idea["proposal"]["change"],
                changed_fields=changes, reviews=reviews, matches=matches)


def decision_outcomes(revision, research, jobs, successes, credits):
    """Only immediate follow-ups are attributable to this decision, not the entire downstream study."""
    ids = set(admitted(research)[0])
    proposals = {item["job"]: key for key, item in research["ideas"].items() if item.get("job")}
    for decision in research["decisions"]:
        if "scheduled" not in decision:
            continue
        tasks = []
        for number in decision["scheduled"]:
            job = jobs[number]
            require(job["revision"] == revision and number > decision["job"], "invalid decision handoff")
            task = dict(job=number, action=job["action"], status=job["status"])
            if number in proposals:
                key = proposals[number]
                task.update(proposal=key, eligible=key in ids, contribution=credits[key]["kind"])
                if job["action"] == "evolve":
                    task["evolution"] = evolution_trace(research, decision, key, successes)
            elif number in successes and successes[number]["result"].get("safety") == "hold":
                task["status"] = "held"
            elif number in successes and "verdict" in successes[number]["result"]:
                task.update(target=job["data"]["target"], verdict=successes[number]["result"]["verdict"])
            tasks.append(task)
        yield dict(revision=revision, job=decision["job"], choice=decision["choice"],
                   suggested=decision["suggested"], superseded=decision["superseded"], tasks=tasks)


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
    tools, failures = Counter(), Counter()
    overviews, historical, uptake = Counter(), Counter(), Counter()
    studies = {row["revision"]: row["research"]["study"] for row in s.get("history", [])}
    for i, call in enumerate(calls, 1):
        job, packet = jobs[call["job"]], call["packet"]
        receipt = call.get("receipt") or {}
        tools.update(receipt.get("tools", {}))
        failures.update(receipt.get("tool_failures", {}))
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
        overview = packet["inputs"].get("overview")
        if overview:
            origin = successes.get(overview["job"])
            require(origin and origin["ended"] <= call["started"] and origin["result"] == overview["result"]
                    and jobs[origin["job"]]["revision"] == job["revision"]
                    and origin["packet"]["action"] == "overview", "overview delivery mismatch")
            overviews[job["role"]] += 1
        previous = packet["inputs"].get("prior_overview")
        if previous:
            old = successes.get(previous["job"])
            revision = previous["revision"]
            study = studies.get(revision)
            require(old and study and revision < job["revision"] and old["ended"] <= call["started"]
                    and jobs[old["job"]]["revision"] == revision and old["packet"]["action"] == "overview"
                    and previous["result"] == {k: old["result"][k] for k in OVERVIEW_FIELDS}
                    and previous["goal"] == study["goal"] and previous["criterion"] == study["criterion"],
                    "historical overview delivery mismatch")
            historical[job["role"]] += 1
        times.append((call["started"], 1))
        if call["ended"] is not None:
            times.append((call["ended"], -1))
            entry = results[i]
            require(entry["result_hash"] == digest(call["result"]) and entry["receipt"] == call["receipt"]
                    and entry["job"] == job["id"] and entry["status"] == call["status"]
                    and entry.get("error") == call.get("error"),
                    "settlement mismatch")
        if call["status"] != "done":
            continue
        require(job["id"] not in successes and job["status"] == "done", "duplicate job")
        check_answer(packet, call["result"])
        if "uptake" in call["result"] and call["result"].get("safety") != "hold":
            require(version or overview or previous, "unattributed feedback response")
            uptake[call["result"]["uptake"]["disposition"]] += 1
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
    outcomes = []
    if s.get("research"):
        replay = calculator("ranking")
        previous_research = {}
        for record in [*s.get("history", []), dict(revision=s["revision"], research=s["research"])]:
            r = record["research"]
            if "prior_checks" in r:
                require(r["prior_checks"] == carry_checks(previous_research), "prior checks changed")
            previous_research = r
            audit_evidence(r, successes, jobs)
            for item in r["overviews"]:
                require(item["result"] == successes[item["job"]]["result"], "changed overview")
            table = rankings(r, replay)
            for key, idea in r["ideas"].items():
                require(all(k in r["ideas"] and k < key for k in idea["parents"]), "bad lineage")
                if idea["job"]:
                    require(successes[idea["job"]]["result"] == idea["proposal"], "proposal mismatch")
            latest = {}
            for mid, match in enumerate(r["matches"], 1):
                pair = tuple(match["pair"])
                basis = match.get("basis", {})
                if pair in latest and "prior_checks" in r:
                    expected = new_basis(r, latest[pair], basis["review_counts"])
                    require(expected and basis.get("new_evidence") == expected
                            and basis.get("reassessment_of") == latest[pair]["id"],
                            "unsubstantiated reassessment")
                latest[pair] = match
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
                if "review_counts" in match.get("basis", {}):
                    require(exhibits[0] == ballot(r, match, False), "changed review exhibits")
            children = [k for k, idea in r["ideas"].items() if idea["parents"]]
            stats = research_stats(r, table)
            outcomes.extend(decision_outcomes(record["revision"], r, jobs, successes, stats["contributions"]))
            history.append(dict(revision=record["revision"], candidates=len(r["ideas"]),
                                task_type=task_type(r["study"], r.get("plan")), requirements=r.get("requirements", []),
                                contributions=stats["contributions"], strategy=stats, predictions=contrasts(r),
                                reviews=sum(map(len, r["reviews"].values())), edges=len(r["edges"]),
                                children=children, matches=sum("record" in m for m in r["matches"]),
                                child_matches=sum("record" in m and bool(set(m["pair"]) & set(children))
                                                  for m in r["matches"]),
                                decisions=[d["choice"] for d in r["decisions"]], standings=table))
    last_hash = next((e["data"] for e in reversed(events) if e["kind"] == "state_hash"), None)
    if "integrity_version" in s or last_hash:
        require(last_hash == state_hash(s, snap["jobs"]), "ledger state or queue changed")
    policies = [row["policy"] for row in dispatch.values() if "competition" in row["policy"]]
    decisions = [c for c in successes.values() if c["packet"]["action"] == "decide"
                 and c["result"].get("safety") != "hold"
                 and "predecision" in c["packet"]["inputs"]]
    agreed = sum(c["result"]["choice"] == c["packet"]["inputs"]["predecision"]["suggested"]
                 for c in decisions)
    allocation = dict(assessed_dispatches=len(policies), outcomes=outcomes,
                      contested_dispatches=sum(row["competition"] for row in policies),
                      decisions=len(decisions), accepted=agreed, overrides=len(decisions)-agreed,
                      parallel_decisions=sum(c["packet"]["inputs"]["allocation"]["concurrent"]
                                             for c in decisions),
                      deferred=sum(e["kind"] == "deferred" for e in events))
    reported = [c["receipt"].get("context") for c in successes.values()
                if c["receipt"].get("provider") == "host"]
    host = dict(completed=len(reported), distinct_contexts=len({name for name in reported if name}),
                missing_context=sum(not name for name in reported))
    return dict(status=snap["status"], revisions=history, allocation=allocation, host=host,
                shell_probe=s.get("shell_probe"),
                feedback_versions=len(s["feedback"]),
                overview_dispatches=overviews, historical_overview_dispatches=historical, reported_use=uptake,
                feedback_dispatches=uses, distinct_weights=len(weights), peak_inflight=peak,
                successful_codex_contexts=len(set(contexts)),
                all_successes_distinct_codex=bool(successes) and len(set(contexts)) == len(successes),
                actions=Counter(c["packet"]["action"] for c in calls),
                attempts=Counter(c["status"] for c in calls),
                tools=tools, tool_failures=failures,
                attempts_with_tool_telemetry=sum("tools" in (c["receipt"] or {}) for c in calls),
                partial_receipts=sum((c["receipt"] or {}).get("partial") is True for c in calls),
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


def prediction_lines(study, data, *, brief=False):
    if not data:
        return []
    limit = 6 if brief else None

    def omitted(items, label):
        if limit and len(items) > limit:
            lines.append(f"- 另有 {len(items) - limit} 项{label}，详见完整记录。")

    lines = ["", "## 共同预测与可区分的条件", ""]
    profiles = data["profiles"]
    if profiles:
        lines.append(f"当前 {len(data['eligible'])} 个合格版本在可比条件下给出 {len(profiles)} 套数值预测。"
                     "相同预测只计一次，仍保留各自的机制。")
    if shared := data["shared"]:
        shown = list(shared.items())[:limit]
        lines += ["", "- 共同预测　" + "，".join(f"{prose(k)} = {prose(v)}" for k, v in shown)]
        omitted(shared, "共同预测")
    if best := data["most_separating"]:
        names = prose("、".join(best[:limit]))
        if limit and len(best) > limit:
            names += f" 等 {len(best)} 项"
        lines += ["", names + " 能区分的预测对最多。", ""]
        differences = data["differences"]
        order = sorted(differences, key=lambda case: -differences[case]["separated_pairs"])
        for case in order[:limit]:
            row = differences[case]
            readings = "，".join("、".join(group["versions"]) + " → " + prose(group["value"])
                               for group in row["groups"])
            lines.append(f"- {prose(case)}（{prose(study['cases'][case])}）　{readings}。"
                         f"可区分 {row['separated_pairs']} / {data['pairs']} 对预测。")
        omitted(order, "分歧")
        lines += ["", "先核对单位、测量分辨率、误差和获取成本。盲测数据须继续封存，可另拟独立对照。"
                  "若读数与所有预测都不符，应复查共同前提。"]
    elif profiles:
        lines += ["", "这批可比条件无法区分各版本。可改换输入或观测量，寻找预测会分开的情形。"]
    if data["manual"]:
        lines += ["", "以下条件有缺项、重复或非纯数字，须另核对，未用于分组。"]
        for case, versions in list(data["manual"].items())[:limit]:
            lines.append(f"- {prose(case)}　" + "、".join(versions))
        omitted(data["manual"], "待核条件")
    if profiles:
        lines += ["", "以上只比较同一条件下的点预测，不能证明预测正确，也不改变排名。"]
    return lines


def changes(state):
    """Compare two research versions without reusing the previous ranking."""
    if not state.get("history"):
        return []
    previous = state["history"][-1]
    old, now = previous["research"], state["research"]
    if quarantined(old):
        return ["上一版曾因风险暂停，其正文仅留在内部审计记录中。"]
    left, right = set(admitted(old)[0]), set(admitted(now)[0])
    lines = [f"## 从第 {previous['revision']} 版到第 {state['revision']} 版", ""]
    if old["overviews"]:
        lines.append("- 旧版判断（仅供复核）　" + prose(old["overviews"][-1]["result"]["conclusion"]))
    for field, name in (("goal", "研究问题"), ("criterion", "比较标准")):
        if old["study"][field] != now["study"][field]:
            lines.append(f"- 原{name}　" + prose(old["study"][field]))
    new = sorted(set(now["study"].get("sources", {})) - set(old["study"].get("sources", {})))
    if new:
        lines.append("- 新增材料　" + prose("、".join(new)))
    for person in now.get("scientists", []):
        if person["revision"] == state["revision"]:
            lines.append(f"- 研究者意见　{person['target']}　" + prose(person["comment"]))
    for key in sorted(right - left):
        lines.append(f"- 新获比较资格　{key}　" + prose(now["ideas"][key]["proposal"]["title"]))
    for key in sorted(left - right):
        reasons = blocked_by(now, key)
        title = prose(now["ideas"][key]["proposal"]["title"])
        if not now["reviews"].get(key) and key not in now.get("withdrawn", {}):
            lines.append(f"- 待重新审查　{key}　{title}")
            continue
        if not reasons:
            reasons = ["同义归并或尚缺关系核对"]
        lines.append(f"- 当前失去比较资格　{key}　{title}　" + prose("，".join(reasons)))
    lines.append("资格变化仅说明比较条件的核对结果。旧版票数和名次没有带入本版。")
    return lines


def execution_notes(info):
    """Do not mistake multiple tickets, roles or host labels for independent reviews."""
    lines = []
    if info["revisions"] and (kind := info["revisions"][-1]["task_type"]):
        conditions = "、".join(info["revisions"][-1]["requirements"]) or "遵从基本评审与研究范围"
        lines += ["", f"研究类型　{TASK_TYPES[kind]}。比较前的必要条件　{conditions}。"]
    attempts, host = info["attempts"], info["host"]
    if attempts["failed"] or attempts["unknown"]:
        unresolved = info["status"]["status"] == "needs_resolution"
        note = ("先核对在途请求和剩余调用额度，再处理未结任务。" if unresolved else
                "上述尝试均计入已用调用，缺失用量保留未知。")
        lines += ["", f"累计失败 {attempts['failed']} 次，未确认结果 {attempts['unknown']} 次。" + note]
        if info["partial_receipts"]:
            lines.append(f"- 有 {info['partial_receipts']} 项仅取得部分回执。只计入已报告的用量和工具事件，"
                         "不能据此认定任务已完成。")
        for item in info["status"]["pending"]:
            if hint := item.get("diagnostic") or item.get("validation"):
                lines.append(f"- 任务 {item['id']}　{prose(hint)}")
        if unresolved and info["shell_probe"] and not any(info["shell_probe"].values()):
            lines.append("- Windows 命令探测未成功。可在有权限的终端用 `doctor --check-shell` 复测，"
                         "或由宿主接续原研究。")
    if host["completed"]:
        lines += ["", f"宿主提交 {host['completed']} 项，自报 {host['distinct_contexts']} 个不同上下文，"
                  f"其中 {host['missing_context']} 项未报上下文。"
                  "同一上下文兼任多项角色属于自审。任务并存和不同署名都不能证明评审独立。"]
    return lines


def brief_report(snapshot, info):
    state, status = snapshot["state"], snapshot["status"]
    r = state.get("research")
    study = r["study"] if r else state["config"]["study"]
    lines = ["# 研究简报", "", prose(study["goal"]), "",
             f"第 {state['revision']} 版　`{status['status']}`　已派发 {state['issued']} / {state['limit']} 项"]
    lines.extend(execution_notes(info))
    if not r:
        lines += ["", "尚未收到研究结果。"]
    else:
        settled = status["status"] in ("complete", "insufficient")
        overview = r["overviews"][-1]["result"] if settled and r["overviews"] else None
        if not overview:
            lines += ["", "本版尚无最终综述。等待未结工作或处理下方列出的风险与缺口。"]
        else:
            lines += ["", "## 当前判断", ""]
            if status["status"] == "insufficient":
                lines += ["**尚无满足全部比较条件的候选。**", ""]
            lines += [prose(overview["conclusion"])]
            if overview.get("evidence"):
                keys = list(dict.fromkeys(ref["source"] for ref in overview["evidence"]))
                lines += ["", "依据　" + prose("、".join(keys)) + "。引文与适用范围见完整记录。"]
        if diff := changes(state):
            lines += ["", *diff]
        last = info["revisions"][-1]
        coverage = last["standings"]["coverage"]
        undecided = last["strategy"]["unresolved"]
        lines += ["", "## 证据与分歧", "",
                  f"{len(admitted(r)[0])} / {len(r['ideas'])} 项具备比较资格。"
                  f"有效配对 {coverage['scored_pairs']} / {coverage['possible_pairs']}，"
                  f"分歧或弃权 {len(undecided)} 对。偏好票不能证明机制成立。"]
        for gap in r.get("source_gap", {}).values():
            lines.append("- 待核　" + prose(gap))
        if overview:
            lines += ["", "- 分歧　" + prose(overview["disagreements"]),
                      "- 局限　" + prose(overview["limitations"])]
        lines.extend(prediction_lines(study, last["predictions"], brief=True))
        if overview:
            lines += ["", "## 下一项检验", "", prose(overview["next_test"]),
                      "", "改判条件　" + prose(overview["change_if"])]
        if r.get("deferred"):
            lines += ["", f"还有 {len(r['deferred'])} 项延期安排，见完整研究记录。"]
    if status["pending"]:
        lines += ["", f"未结任务 {len(status['pending'])} 项。用 `status` 核对任务编号和状态。"]
    return "\n".join(lines).rstrip() + "\n"


def report(snapshot, *, brief=False):
    s, state = snapshot["state"], snapshot["status"]
    info = audit(snapshot)
    holds = s.get("research", {}).get("holds", [])
    if holds:
        # Neither the goal nor the free-text reason is necessarily safe to disclose.
        refs = "、".join(f"#{h['job']}" for h in holds)
        return (f"# 研究暂停\n\n第 {s['revision']} 版，已派发 {s['issued']} / {s['limit']} 项。\n\n"
                f"任务 {refs} 有风险待研究者处理（`needs_review`）。本版暂不交付研究内容。"
                "请在获准的研究目录核对原始记录，用 `change` 说明修订后的目标或授权范围。\n")
    if s.get("research", {}).get("pending_clearance"):
        return (f"# 风险复核中\n\n第 {s['revision']} 版，已派发 {s['issued']} / {s['limit']} 项。"
                "已收到新指引，待重新核查后再交付正文。请查看任务状态和剩余额度。\n")
    if brief:
        return brief_report(snapshot, info)
    r = s.get("research")
    study = r["study"] if r else s["config"]["study"]
    usage = state["usage"]
    lines = ["# 研究记录", "", prose(study["goal"]), "", "比较标准　" + prose(study["criterion"]), "",
             f"状态 `{state['status']}`，第 {state['revision']} 版。已派发 {usage['calls']} / {state['limit']} 项，"
             f"峰值同时在途 {info['peak_inflight']} 项。已报告 {usage['reported_tokens']} 个 token，"
             f"有 {usage['unmetered']} 项用量未知。"]
    lines.extend(execution_notes(info))
    if info["attempts_with_tool_telemetry"]:
        lines += ["", f"有 {info['attempts_with_tool_telemetry']} 项回执提供工具事件。"
                  "次数只统计宿主报告的项目，外层派发上限不包含工具和嵌套调用。"]
        for tool, n in sorted(info["tools"].items()):
            lines.append(f"- {prose(tool)}　{n} 次，其中报告失败 {info['tool_failures'][tool]} 次")
    if study.get("searches"):
        coverage = source_coverage(study)
        lines += ["", "## 检索与来源", "",
                  f"有可定位文本 {coverage['passages']} 份，已登记 {coverage['origins']} 个来源标识，"
                  f"另有 {len(coverage['unassigned'])} 份未标明来源分组。"
                  "不同标识仍可能共用数据，不能据此推定独立复现。", ""]
        for group in coverage["shared"]:
            lines.append(f"- 同源记录　{prose(group['origin'])}　{prose('、'.join(group['sources']))}")
        for item in study["searches"]:
            lines.append(f"- {prose(item['provider'])}　{prose(item['query'])}　"
                         f"{prose(item['error'] or item['status'])}，命中 {item['found']}，"
                         f"收录 {len(item['keys'])}，跳过 {item['skipped']}")
        for key, meta in study["catalog"].items():
            lines.append(f"- {prose(key)}　{prose(meta['kind'])}　{prose(meta.get('title', ''))}"
                         f"　{prose(meta['locator'])}　{prose(meta['accessed'])}")
            if meta.get("quote_match") == "passage":
                lines.append("  - 复读原段包含首次摘录。已保留较长原段，需核对否定、限定和上下文。")
            if meta.get("quote_match") == "inline_math":
                lines.append("  - 仅去掉行内公式分隔符和紧邻分隔符的内侧空白后，两次摘录一致。"
                             "两版摘录均保留在检索记录中。")
    if r:
        if r.get("scientists") or r.get("interventions"):
            lines += ["", "## 研究者的评审与处置", ""]
            for row in r["scientists"]:
                lines.append(f"- 第 {row['revision']} 版 {row['target']}　{prose(row['reviewer'])}"
                             f"（{prose(row['expertise'])}）　{prose(row['recommendation'])}　"
                             f"{prose(row['comment'])}　改判条件　{prose(row['change_if'])}　"
                             f"利益冲突　{prose(row['conflict'])}")
            for row in r["interventions"]:
                lines.append(f"- 第 {row['revision']} 版 {row['target']}　{row['action']}　{prose(row['reason'])}")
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
            for ref in overview["evidence"]:
                lines.append(f"- 依据 {prose(ref['source'])}「{prose(ref['quote'])}」　{prose(ref['support'])}")
            if overview.get("experts"):
                lines += ["", "### 建议请谁复核", ""]
                for expert in overview["experts"]:
                    name = "" if expert["person"] == "none" else (
                        f"　{prose(expert['person'])}（{prose(expert['source'])}）")
                    lines.append(f"- {prose(expert['specialty'])}{name}　{prose(expert['question'])}"
                                 f"　回避检查　{prose(expert['conflict_check'])}")
        if diff := changes(s):
            lines += ["", *diff]
        if r.get("deferred"):
            lines += ["", "## 延期工作", "", "以下为当时未能在剩余额度内完成的工作，追加后按当前资格重估。"]
            for entry in r["deferred"]:
                lines.append(f"- {prose(entry['action'])}　{prose(entry['subject'])}　"
                             f"预计 {entry['cost']} 项，另需预留综述。")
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
            if added := m.get("basis", {}).get("new_evidence"):
                lines.append(f"  - 复核 {m['basis']['reassessment_of']}，新增引文　" + "，".join(
                    f"{item['target']} 任务 #{item['job']} {prose(item['source'])}" for item in added))
        lines.extend(prediction_lines(study, info["revisions"][-1]["predictions"]))
        lines += ["", "## 候选与反例", ""]
        _, aliases = admitted(r)
        for key, idea in r["ideas"].items():
            p = idea["proposal"]
            lines += [f"### {key}　{prose(p['title'])}", "", *proposal_lines(p)]
            credit = info["revisions"][-1]["contributions"][key]
            lines.append(f"- 研究内增量　{prose(credit['kind'])}　{prose(credit['source'])}　"
                         f"{prose(credit['basis'])}")
            if credit["forecast_overlap"]:
                lines.append("- 相同预测序列出现于 " + prose("、".join(credit["forecast_overlap"]))
                             + "。仍需核对机制是否相同。")
            if idea["parents"]:
                lines.append("- 父项　" + "，".join(idea["parents"]) + "。修订　" + prose(p["change"]))
            reasons = blocked_by(r, key)
            if reasons:
                lines.append("- 未入赛　" + prose("，".join(reasons)))
            if key in aliases:
                lines.append("- 同义代表　" + aliases[key])
            for item in r.get("prior_checks", {}).get(key, {}).get("counterevidence", []):
                claim = item.get("question", {}).get("premise") or item["finding"]["claim"]
                detail = item["finding"].get("quote") or item["finding"]["check"]
                lines.append(f"- 前版反证 #{item['job']}　{prose(claim)}　{prose(detail)}")
            for row in r["reviews"].get(key, []):
                v = row["result"]
                method = row.get("method", "review")
                lines.append(f"- 审查 `{method}` / `{v['verdict']}`　{prose(v['objection'])}　改判条件　{prose(v['change_if'])}")
                if method == "simulation":
                    has_run = row.get("run_observed")
                    mode = "有计算说明和工具记录，仍需复算" if has_run else (
                        "思想实验" if v["mode"] == "thought" else "未核实实算")
                    lines.extend([f"  - {mode}　{prose(v['artifact'])}",
                                  f"  - 正例　{prose(v['positive'])}　负例　{prose(v['negative'])}"])
                elif method == "full":
                    lines.append(f"  - 查新范围　{prose(v['scope'])}　最近先例　{prose(v['closest'])}　"
                                 f"初判　{prose(v['novelty'])}　{prose(v['increment'])}")
                elif method == "recheck":
                    lines.append(f"  - 旧异议　{prose(v['disposition'])}　{prose(v['reason'])}")
                    for cleared in v.get("resolutions", []):
                        lines.append(f"  - 解除异议 #{cleared['job']}　{prose(cleared['basis'])}")
                for ref in v.get("evidence", []):
                    relation = ref.get("stance") or ref.get("relation") or "原文"
                    claim = ref.get("claim") or v["premise"]
                    if "subject" in ref:
                        claim = SUBJECTS[ref["subject"]] + "　" + claim
                    lines.append(f"  - {prose(claim)}　{prose(relation)}　{prose(ref['source'])}"
                                 f"「{prose(ref['quote'])}」　{prose(ref['support'])}")
            for batch in r.get("investigations", {}).values():
                if batch["target"] != key:
                    continue
                lines.append(f"- 前提复核　会话记录 {prose(batch.get('contexts', 'pending'))}")
                for i, question in enumerate(batch["questions"]):
                    check = batch["checks"].get(str(i), {}).get("result", {})
                    effect = premise_effect(question, check.get("status"))
                    label = {"supported": "符合前提", "refuted": "与前提冲突", "unresolved": "未定"}[effect]
                    subject = SUBJECTS.get(question.get("subject"), "旧版未区分对象")
                    lines.append(f"  - {subject}　{prose(question['premise'])}　{label}")
                    lines.append(f"    - {prose(question['question'])}　{prose(check.get('status', '待核'))}"
                                 f"　{prose(check.get('check', ''))}")
            lines.append("")
        policy = info["allocation"]
        if policy["assessed_dispatches"]:
            lines.extend(["## 资源分配", "",
                          f"有 {policy['contested_dispatches']} / {policy['assessed_dispatches']} 次"
                          f"派发时待办超过空位。主持者决策 {policy['decisions']} 次，"
                          f"其中 {policy['parallel_decisions']} 次发生在其他工作仍在进行时，"
                          f"{policy['overrides']} 次另选行动。", ""])
            stats = info["revisions"][-1]["strategy"]
            for name, row in stats["methods"].items():
                lines.append(f"- {prose(name)}　采用 {row['attempts']} 次，入赛 {row['admitted']} 项，"
                             f"初步判为新增机制 {row['new_mechanisms']} 项。")
            lines.append("组合方法分别计入，研究内的差异判断仍需外部查证。")
            parents = stats["parent_comparisons"]
            lines.append(f"父子直接比较 {parents['tested']} / {parents['links']}，"
                         f"子代获偏好 {parents['wins']}，平局 {parents['draws']}，"
                         f"失利 {parents['losses']}。")
        if s["feedback"] or r["decisions"]:
            lines += ["", "## 反馈与后续行动", ""]
            for item in s["feedback"]:
                if item["revision"] == s["revision"]:
                    lines.append(f"- 反馈 {item['version']}　" + prose(item["result"]["review_check"]))
            links = {item["job"]: item["tasks"] for item in info["allocation"]["outcomes"]}
            for d in r["decisions"]:
                suggestion = (f"（建议 {prose(d['suggested'])}）" if "suggested" in d else "")
                status = "，条件已变，未执行" if d.get("superseded") else ""
                lines.append(f"- `{d['choice']}`{suggestion}　" + prose(d["reason"]) + status)
                for task in links.get(d["job"], []):
                    detail = ""
                    if task.get("proposal"):
                        eligible = "具备资格" if task["eligible"] else "当前未入赛"
                        detail = f"　{task['proposal']}（{eligible}，{prose(task['contribution'])}）"
                    elif task.get("verdict"):
                        detail = f"　{task['target']}（{task['verdict']}）"
                    lines.append(f"  - 直接安排任务 {task['job']}　{task['action']}　{task['status']}{detail}")
                    if trace := task.get("evolution"):
                        leads = (trace["selection"] or {}).get("leaders", {})
                        wins = [mid for lead in leads.values() for mid in lead["wins"]]
                        prior = "。选父时的胜场 " + "、".join(wins) if wins else ""
                        checks = "、".join(f"#{v['job']} {v['verdict']}" for v in trace["reviews"])
                        games = "、".join(f"{m['id']} {m['winner'] or m['status']}" for m in trace["matches"])
                        lines += [f"    - 选父依据　{prose(d['reason'])}{prior}。修订目标　{prose(trace['focus'])}",
                                  f"    - 修订说明　{prose(trace['change'])}。子代评审　{checks or '待审'}。"
                                  f"重新比较　{games or '尚无场次'}"]
    if info["reported_use"]:
        excluded = {v["revision"] for v in s.get("history", []) if quarantined(v["research"])}
        hidden = {job["id"] for job in snapshot["jobs"] if job["revision"] in excluded}
        notes = []
        for call in snapshot["calls"]:
            used = (call["result"] or {}).get("uptake") if call["status"] == "done" else None
            if used and call["job"] not in hidden and call["result"].get("safety") != "hold":
                notes.append(f"- 第 {call['id']} 项　{prose(used['disposition'])}　"
                             f"{prose(used['reason'])}　影响　{prose(used['effect'])}")
        if notes:
            lines += ["", "## 反馈与综述的使用", "", "以下为研究任务自报，须结合后续表现核对。", *notes]
    if state["pending"]:
        lines += ["", "## 未完成任务", ""]
        for item in state["pending"]:
            lines.append(f"- {item['id']}　{item['name']}　{item['status']}")
    return "\n".join(lines).rstrip() + "\n"
