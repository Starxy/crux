"""Apply a researcher's comparison conditions to evidence, independent of a model's vote."""
import re

from ledger import require

SUBJECTS = {"necessary": "必要前提或预测", "alternative": "替代解释", "boundary": "外推边界",
            "background": "背景或先例", "unclear": "对象待核"}
REQUIREMENTS = ("sources", "external", "novelty", "original", "independent", "observation", "computed")
TASK_TYPES = {"discovery": "开放式科学发现", "bounded": "限定材料研究",
              "formal": "形式推导", "analysis": "已有数据分析"}


def task_type(study, plan=None):
    """The researcher's scope wins. Preserve the original conditions of archived plans."""
    if "task_type" in study:
        return study["task_type"]
    plan = plan or {}
    kind = plan.get("task_type")
    if (kind == "analysis" and not study.get("cases") and not plan.get("material_limits")
            and any("literature" in r["methods"] for r in plan["routes"][:2])):
        # A literature-led open search cannot rely on an unspecified dataset.
        return "discovery"
    return kind


def prior_sources(study):
    """A searchable text with a recorded origin. A pasted passage may still support a premise."""
    found = {k for row in study.get("searches", []) if row["status"] == "found" for k in row["keys"]}
    return {key for key, item in study.get("catalog", {}).items() if key in found
            and study.get("sources", {}).get(key) and item["kind"] in {"article", "abstract", "database", "file"}}


def requested(study, plan=None):
    """Explicit requirements are a floor. Catch direct mandatory wording even if planning misses it."""
    needs = set(study.get("requirements", ()))
    needs.update((plan or {}).get("requirements", ()))
    if task_type(study, plan) == "discovery":
        needs.add("novelty")
    for field in ("goal", "criterion"):
        for sentence in re.split(r"[。.!！?？\n；;，,]|但(?:是)?|(?:\bbut\b)", study[field].lower()):
            sentence = re.split(
                r"不(?:需要?|要求|必|用|得|可|能|应|要|允许|准|使用|联网|外查|向外)|"
                r"禁止|严禁|避免|无须|无需|勿|\b(?:must not|do not|never|avoid|without|no need)\b",
                sentence, maxsplit=1)[0]
            if "not required" in sentence:
                continue
            if not re.search(r"必须|务必|须先|才(?:能|可)|要求|强制|方可|must|required|before (?:entry|comparison)", sentence):
                continue
            if re.search(r"已核实来源|核实(?:的|过|本地|外部)?来源|验证[的过]?来源|引用来源|可核验来源|verified sources?", sentence):
                needs.add("sources")
            if re.search(r"查新|新颖性|novelty|prior art", sentence):
                needs.add("novelty")
            if re.search(r"外部|联网|外文文献|在线检索|external|web search", sentence):
                needs.add("external")
            if re.search(r"独立(?:核查|检查|验证)(?:关键|必要)?前提|independently verify (?:the )?premises", sentence):
                needs.add("independent")
            if re.search(r"实际(?:计算|复算|运行仿真)|实算结果|actual computation", sentence):
                needs.add("computed")
            if re.search(r"观测评审|观测审查|observation review", sentence):
                needs.add("observation")
    if "original" in needs:
        needs.add("novelty")
    if needs.intersection({"novelty", "external"}):
        needs.add("sources")
    return sorted(needs)


def validate_requirements(study):
    if "task_type" in study:
        require(isinstance(study["task_type"], str) and study["task_type"] in TASK_TYPES, "invalid task_type")
    needs = study.get("requirements", [])
    require(isinstance(needs, list) and all(k in REQUIREMENTS for k in needs)
            and len(set(needs)) == len(needs), "invalid study requirements")


def source_gap(research):
    """Detect missing material before spending the budget on proposals that cannot qualify."""
    needs, study = set(research["requirements"]), research["study"]
    missing = {}
    if task_type(study, research.get("plan")) == "discovery" and not prior_sources(study):
        missing["precedent"] = "缺少已检索、可定位的先例原文。仅在授权材料范围内查找"
    if "external" in needs and not any(row["external"] for row in study.get("catalog", {}).values()):
        missing["external"] = "未核实可用的外部原文"
    if not study.get("sources") and needs.intersection({"sources", "observation"}):
        missing["sources"] = "没有可用于核对主张或观测的原文"
    return missing


def necessary(research):
    needs = set(research.get("requirements", ()))
    methods = []
    if needs.intersection({"sources", "external", "novelty"}):
        methods.append("full")
    for condition, method in (("observation", "observation"), ("computed", "simulation"),
                              ("independent", "decompose")):
        if condition in needs:
            methods.append(method)
    return methods


def source_coverage(study):
    """Multiple passages from one reported origin cannot establish replication."""
    catalog = study.get("catalog", {})
    sources = study.get("sources", {})
    groups, unassigned = {}, []
    for key in sorted(sources):
        origin = catalog.get(key, {}).get("origin", "").strip()
        if origin:
            groups.setdefault(origin, []).append(key)
        else:
            unassigned.append(key)
    return dict(passages=len(sources), origins=len(groups), unassigned=unassigned,
                shared=[dict(origin=name, sources=keys) for name, keys in groups.items() if len(keys) > 1],
                metadata_only=sum(not sources.get(key) for key in catalog))


def successful_tool(receipt, kinds):
    return any(receipt.get("tools", {}).get(kind, 0) > receipt.get("tool_failures", {}).get(kind, 0)
               for kind in kinds)


def observed_calculation(answer, receipt):
    missing = {"-", "?", "unknown", "n/a", "null", "none", "not run", "not computed",
               "not applicable", "未运行", "未实算", "未执行", "无", "未知", "不适用", "无记录", "未提供"}
    return (answer["mode"] == "computed" and answer["artifact"].strip().casefold().rstrip("。.") not in missing
            and successful_tool(receipt, ("command_execution", "mcp_tool_call", "dynamic_tool_call", "computation")))


def premise_effect(question, status):
    """Interpret the answer against the direction committed before the check."""
    if status in (None, "unresolved"):
        return "unresolved"
    return "supported" if status == question.get("expected", "supports") else "refuted"


def premise_key(q):
    return q["premise"].strip(), q["question"].strip(), q.get("expected", "supports")


def premise_review(research, key):
    """Track the same version's outstanding dependencies across separate decompositions."""
    integrated = {row["batch"]: row["job"] for row in research["reviews"].get(key, [])
                  if row.get("method") == "integrate"}
    batches = ((name, batch) for name, batch in research.get("investigations", {}).items()
               if batch["target"] == key)
    required, unclear = {}, {}
    prior = research.get("prior_checks", {}).get(key, {})
    conflicts = [item for item in prior.get("counterevidence", []) if "question" in item]
    for q in prior.get("pending", []):
        identity = premise_key(q)
        if q.get("subject") == "unclear":
            unclear[identity] = q
        else:
            required[identity] = (q, False)
    # Stored JSON object keys sort lexically. Use the original dispatch order (2 before 10).
    for name, batch in sorted(batches, key=lambda pair: pair[1]["job"]):
        # Extensions add checks to the original batch. Only a synthesis queued after them can cover them.
        latest = max((item["job"] for item in batch["checks"].values()), default=batch["job"])
        done = integrated.get(name, 0) > latest
        separate = done and batch.get("contexts") in {"separate_codex", "reported_separate"}
        for index, question in enumerate(batch["questions"]):
            identity = premise_key(question)
            ticket = batch["checks"].get(str(index), {})
            check = ticket.get("result", {})
            effect = premise_effect(question, check.get("status"))
            subject = question.get("subject", "necessary")
            if subject in {"necessary", "unclear"} and effect == "refuted":
                conflicts.append(dict(job=ticket["job"], question=question, finding=check, subject=subject))
            if subject == "unclear":
                unclear[identity] = question
                continue
            if done and effect != "unresolved" and identity in unclear:
                del unclear[identity]
                # Only a completed check of that proposition can settle whom it contradicts.
                for item in list(conflicts):
                    if item["subject"] == "unclear" and premise_key(item["question"]) == identity:
                        conflicts.remove(item)
                        if subject == "necessary":
                            conflicts.append(dict(item, subject="necessary"))
            if subject == "necessary":
                required[identity] = (question, separate and effect == "supported")
    pending = [q for q, supported in required.values() if not supported]
    pending.extend(q for q in unclear.values() if q not in pending)
    return dict(pending=pending, registered=len(required), conflicts=conflicts,
                refuted=any(v["subject"] == "necessary" for v in conflicts),
                unclear_conflict=any(v["subject"] == "unclear" for v in conflicts))


def verification_blockers(research, key, rows, needs):
    reasons = []
    by_method = {row.get("method"): row for row in rows}
    observation = by_method.get("observation", {}).get("result", {})
    if "observation" in needs and not any(ref.get("subject", "necessary") == "necessary"
                                          for ref in observation.get("evidence", [])):
        reasons.append("未核查具体观测与必要预测的关系")
    simulation = by_method.get("simulation", {})
    if "computed" in needs and not simulation.get("run_observed"):
        reasons.append("需要实算结果和工具记录")
    checks = premise_review(research, key)
    if "independent" in needs and (not checks["registered"] or checks["pending"]):
        reasons.append("必要前提未全部通过分开核查")
    return reasons


def open_issues(research, key):
    """A passing specialist check cannot dispose of a different reviewer's objection."""
    issues = dict(research.get("prior_checks", {}).get(key, {}).get("issues", {}))
    for row in research["reviews"].get(key, []):
        result = row["result"]
        for resolution in result.get("resolutions", []):
            issues.pop(resolution["job"])
        if result["verdict"] != "admit" or result.get("severity") == "critical":
            issues[str(row.get("job", "?"))] = dict(
                method=row.get("method", "review"), verdict=result["verdict"], issue=result["issue"],
                objection=result["objection"], change_if=result["change_if"],
                severity=result["severity"], evidence=result["evidence"])
    return issues


def counterevidence(research, key):
    """Keep the actual adverse observation even when a later synthesis omits it."""
    prior = research.get("prior_checks", {}).get(key, {})
    items = [item for item in prior.get("counterevidence", []) if "question" not in item]
    for row in research["reviews"].get(key, []):
        for ref in row["result"].get("evidence", []):
            if ((ref.get("stance") == "refutes" or ref.get("relation") == "disproved")
                    and ref.get("subject", "necessary") in {"necessary", "unclear"}):
                items.append(dict(job=row["job"], finding=ref, subject=ref.get("subject", "necessary")))
    items.extend(premise_review(research, key)["conflicts"])
    return items


def carry_checks(research, targets=None):
    """Keep obligations on the original hypothesis, never its old admissions or scores."""
    result = {}
    for key in research.get("ideas", {}) if targets is None else targets:
        prior = dict(issues=open_issues(research, key), counterevidence=counterevidence(research, key),
                     pending=premise_review(research, key)["pending"])
        if any(prior.values()):
            result[key] = prior
    return result


def blocked_by(research, key):
    """A verdict is recorded verbatim. Eligibility additionally depends on the evidence."""
    if key in research.get("withdrawn", {}):
        return ["研究者撤回：" + research["withdrawn"][key]["reason"]]
    if research.get("holds"):
        return ["风险待研究者处理"]
    rows = research["reviews"].get(key, [])
    if not rows:
        return ["待初审"]
    reasons = []
    if "prior_checks" in research:
        for job, issue in open_issues(research, key).items():
            reasons.append(f"未解决的评审意见 #{job}（{issue['verdict']}）{issue['objection']}")
    elif rows[-1]["result"]["verdict"] != "admit":
        reasons.append("评审未同意入赛")
    needs = set(research.get("requirements", ()))
    reasons.extend(verification_blockers(research, key, rows, needs))
    full = next((row["result"] for row in reversed(rows) if row.get("method") == "full"), {})
    refs = [ref for ref in full.get("evidence", [])
            if ref.get("stance") in {"supports", "precedent"}
            and ref.get("subject") not in {"alternative", "boundary", "unclear"}]
    challenged = {ref["subject"] for ref in counterevidence(research, key)}
    if "necessary" in challenged:
        reasons.append("必要条件有反证，原版撤回")
    if "unclear" in challenged:
        reasons.append("反证对象待核，暂不比较")
    if "sources" in needs and not refs:
        reasons.append("完整评审缺少核实过的来源和原文")
    if "external" in needs and not any(
            research["study"].get("catalog", {}).get(ref["source"], {}).get("external") for ref in refs):
        reasons.append("外部依据未核实")
    closest = [ref for ref in refs if ref["source"] == full.get("closest")]
    if "external" in needs:
        closest = [ref for ref in closest if research["study"].get("catalog", {}).get(ref["source"], {}).get("external")]
    if task_type(research["study"], research.get("plan")) == "discovery":
        prior = prior_sources(research["study"])
        closest = [ref for ref in closest if ref["source"] in prior and ref["stance"] == "precedent"]
        missing = {"", "?", "-", "unknown", "n/a", "none", "unresolved", "待核", "未知", "无", "不详", "未提供"}
        if any(full.get(k, "").strip().casefold().rstrip("。.") in missing for k in ("scope", "increment")):
            reasons.append("查新范围或相对先例的增量未说明")
        if not any(ref["stance"] == "supports" and ref["subject"] == "necessary" for ref in refs):
            reasons.append("缺少支持必要前提或观测基础的原文")
    if "novelty" in needs and (not closest or full.get("novelty", "unresolved") == "unresolved"):
        reasons.append("最接近的先例或新颖性待核")
    if "original" in needs and full.get("novelty") != "distinct":
        reasons.append("尚未与已知先例区分")
    return reasons


def blocked(research):
    return {k: reasons for k in research["ideas"] if (reasons := blocked_by(research, k))}


def audit_evidence(research, successes, jobs):
    from ledger import digest
    from library import corroborates, quote_match, registered_passage, separate_lookups
    study = research["study"]
    for key, meta in study.get("catalog", {}).items():
        text = study.get("sources", {}).get(key, "")
        require(meta["excerpt_hash"] == digest(text) and key == "S-" + digest((meta["origin"], text))[:16],
                "source passage changed")
        require(not meta["external"] or (text and meta["kind"] in {"article", "abstract", "database"}),
                "unsupported external source")
        if meta.get("verification") == "corroborated":
            find, check = [successes[j] for j in meta["jobs"]]
            require(find["ended"] <= check["started"] and separate_lookups([find["receipt"], check["receipt"]]),
                    "missing source corroboration")
            require(find["packet"]["action"] == "discover" and check["packet"]["action"] == "confirm"
                    and any(row["id"] == f"L{i}"
                            and (registered_passage(lead, row) if "quote_match" in meta else lead["quote"]) == text
                            and all(lead[field] == meta[field] for field in ("kind", "locator", "version", "origin"))
                            and corroborates(lead, row)
                            and ("quote_match" not in meta or meta["quote_match"] == quote_match(lead, row))
                            for i, lead in enumerate(find["result"]["leads"], 1)
                            for row in check["result"]["checks"]), "source confirmation changed")
    for key, rows in research["reviews"].items():
        for row in rows:
            call = successes.get(row["job"])
            require(call and jobs[row["job"]]["data"]["target"] == key and row["result"] == call["result"]
                    and row.get("method", call["packet"]["action"]) == call["packet"]["action"],
                    "review changed")
    for batch in research.get("investigations", {}).values():
        require(batch["questions"] == successes[batch["job"]]["result"]["questions"],
                "changed verification questions")
        for item in batch["checks"].values():
            require(item["result"] == successes[item["job"]]["result"], "changed verification result")
    for batch in research.get("searches", {}).values():
        found = successes[batch["job"]]["result"]
        require(batch["queries"] == found["queries"] and
                batch["leads"] == {f"L{i}": lead for i, lead in enumerate(found["leads"], 1)},
                "changed discovery")
        if "confirm" in batch:
            require(batch["checks"] == successes[batch["confirm"]]["result"]["checks"],
                    "changed source checks")
    if "requirements" in research:
        require(requested(study, research.get("plan")) == research["requirements"],
                "changed evidence requirements")
