"""Inspectable advice for an autonomous supervisor. No score decides a scientific claim."""
from collections import Counter

from budget import assessment_cost, match_cost, proposal_cost, provisional_cost, review_cost
from methods import ASSESS, GENERATION, for_action
from predictions import for_pair


def signals(stats):
    reviews = stats["issues"]
    parents = stats["parent_comparisons"]
    return dict(major=sum(v["critical"] + v["major"] for v in reviews.values()),
                repeated=sum(v["repeated"] for v in stats["methods"].values()),
                concentrated=(stats["families"]["largest_share"] or 0) >= .75,
                stale=stats["trend"]["unchanged_candidate_mechanisms"] >= 5,
                failed_children=parents["losses"], disputes=stats["unsettled"])


def weights(stats, backlog):
    change = signals(stats)
    explorer = int(change["concentrated"]) + min(3, change["repeated"] + change["failed_children"])
    return {"generation": (4 if stats["candidates"] < 2 else 1) + explorer,
            "reflection": 3 + backlog["reflection"] + min(4, change["major"]),
            "proximity": 3 + len(stats["leaders"]) + min(2, change["repeated"]),
            "ranking": 4 + min(3, change["disputes"]),
            "evolution": 2 + len(stats["leaders"]) + int(bool(change["major"])),
            "meta-review": 2 + change["disputes"] + int(change["stale"]),
            "supervisor": 3 + int(change["stale"])}


def prices(r, choices, pair):
    proposal = proposal_cost(r)
    costs = dict(batch=proposal * 2, expand=proposal, route=proposal, evolve=proposal, combine=proposal, branch=2 * proposal,
                 discover=2 + (review_cost(r) + 1) * len(r["ideas"]),
                 compare=match_cost(pair) if pair else 0, finish=0, wait=0)
    if not r.get("routes_open", True):
        costs["discover"] = 2
        costs["provisional"] = provisional_cost(r)
    quoted = {}
    for choice in choices:
        action, _, target = choice.partition("/")
        quoted[choice] = assessment_cost(r, target, action) if action in ASSESS else costs.get(action, 1)
    return quoted


def propose_action(r, info, spendable):
    stats, choices = info["progress"], info["choices"]
    flags = signals(stats)
    reasons, ordered = [], []
    targets = sorted(r["reviews"])
    recent = [decision["choice"] for decision in r["decisions"][-2:]]

    def propose(action, reason):
        if action in choices and action not in ordered:
            ordered.append(action)
            reasons.append(dict(choice=action, reason=reason))

    if info.get("allocation", {}).get("concurrent"):
        for option in choices:
            if option.startswith("route/"):
                propose(option, "已有初审完成，另一条路线尚在运行，可并行核查计划中的独立方向")
    if info.get("continued"):
        reasons.append(dict(choice="continue", reason="研究者追加了资源，复核上次综述尚未解决的问题"))
    if paused := stats.get("paused_comparisons"):
        reasons.append(dict(choice="pause", reason="、".join(paused) +
                            " 连续未分出胜负，自动比较暂停。核查反例、取得新证据或交付分歧"))
    if info.get("source_gap"):
        propose("discover", "必要来源缺失，检查先前检索的失败和材料范围，优先考虑不同的核对办法")
        propose("provisional", "原始观测可能仍能支持有条件的判断，避免声称满足比较条件")
    if any("外部依据" in reason for gaps in info["blocked"].values() for reason in gaps):
        propose("discover", "尚无可核对的外部依据，先找先例或反证")
    for key in targets:
        result = r["reviews"][key][-1]["result"]
        pending = info.get("pending_premises", {}).get(key, [])
        verify = f"decompose/{key}"
        if (pending and "independent" in r.get("requirements", []) and verify not in recent
                and result["verdict"] != "reject"
                and not any("撤回" in reason for reason in info["blocked"].get(key, []))):
            propose(verify, f"{key} 有 {len(pending)} 个前提仍需独立核查。先判断新材料或分开核查能否解决")
        issue = result.get("issue")
        if result.get("severity") in {"major", "critical"}:
            action = {"identification": "decompose", "logic": "decompose", "measurement": "observation",
                      "feasibility": "simulation", "evidence": "full", "novelty": "full"}.get(issue, "recheck")
            option = f"{action}/{key}"
            if option not in recent:
                propose(option, f"{key} 的 {issue} 问题可能改变结论")
    unresolved = set(stats["unresolved"])
    for game in r["matches"]:
        if game["id"] in unresolved:
            cases = for_pair(info.get("predictions"), game["pair"])
            if cases:
                for key in game["pair"]:
                    option = f"observation/{key}"
                    if option not in recent:
                        propose(option, f"{game['id']} 双方在 {'、'.join(cases)} 上预测不同。"
                                "可查授权材料中的独立观测，避开封存数据。缺少观测时可交付判别检验")
            for key in game["pair"]:
                if f"recheck/{key}" not in recent:
                    propose(f"recheck/{key}", "对争议票找新的判别依据，再考虑重评")
    if flags["stale"] and not info.get("continued") and (
            flags["repeated"] >= 2 or flags["failed_children"] >= 2):
        propose("finish", "新增版本没有扩大机制覆盖，评估继续推理是否需要新的外部观测")
    pair = info.get("next_pair")
    if pair and pair["basis"].get("direct") and not stats.get("paused_comparisons"):
        propose("compare", "下一对可直接检验子代相对父项的差异，核对判别条件")
    for key, lead in stats["leader_history"].items():
        if lead["stalled"]:
            propose("expand", f"{key} 的子代连续失利或只是改写，考虑新机制或独立观测")
        elif (not lead["children"] and lead["wins"] and (lead["previous_decisions"] or len(lead["wins"]) > 1)
              and lead["issue"] not in {"none", "unknown"}
              and spendable >= proposal_cost(r) + 4):
            propose(f"evolve/{key}", f"{key} 持续在组内领先（{lead['wins'][-1]}）。"
                    f"针对评审 #{lead['review']} 的 {lead['issue']} 问题提出新检验并留出比较额度")
    if flags["concentrated"] or flags["repeated"] or flags["failed_children"]:
        propose("expand", "已比较的候选过于集中、出现重复或子代直接比较失利，尝试不同前提")
    for key, lead in stats["leader_history"].items():
        if lead["wins"] and not lead["stalled"]:
            propose(f"evolve/{key}", "保留有依据的部分，利用现有反例改进具体预测")
    for action in choices:
        if action.startswith("route/"):
            propose(action, "计划中尚有独立方向，检验遗漏机制")
    propose("expand", "探查未覆盖的解释")
    propose("compare", "补足可比较的配对")
    propose("wait", "等待在途结果，避免重复工作")
    propose("finish", "整合现有证据，列出仍需外部观测的分歧")
    relevant = Counter({name: values["candidates"] for name, values in stats["issues"].items()})
    common = relevant.most_common(1)[0][0] if relevant else None
    generation = "literature" if common in {"novelty", "evidence"} else "expansion"
    untried = stats["untried"]["generate"]
    if untried:
        if generation not in untried:
            generation = untried[0]
        method_basis = "优先给尚未使用的生成方法一次机会，主持者可依适用性改选"
    else:
        # Smooth sparse observations with one success and one miss. These are local signals only.
        def yield_estimate(method):
            data = stats["methods"][method]
            return ((1 + data["new_mechanisms"]) / (2 + data["reviewed"]),
                    (1 + data["admitted"]) / (2 + data["reviewed"]), method == generation)
        generation = max(GENERATION, key=yield_estimate)
        method_basis = "按已审版本带来的合格新机制比例、再按入赛比例建议。各加一次成功和失败，合用时分别记录"

    evolution = {"feasibility": "feasibility", "measurement": "feasibility",
                 "logic": "simplify", "novelty": "diverge"}.get(common, "strengthen")
    if flags["failed_children"]:
        evolution = "diverge"
    return dict(suggested=ordered[0], alternatives=ordered[1:5], reasons=reasons[:5],
                spendable=spendable, costs=prices(r, choices, info.get("next_pair")),
                methods=dict(generate=generation, evolve=evolution), method_basis=method_basis, signals=flags)


def selection(answer, inputs, kind):
    chosen = for_action(kind, answer["methods"])
    if chosen:
        return chosen
    return [inputs["predecision"]["methods"][kind]]
