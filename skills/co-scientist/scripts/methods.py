"""Scientifically distinct products expected from the selected methods."""
from ledger import require

GENERATION = {
    "literature": dict(precedent=str, counterevidence=str, gap=str),
    "debate": dict(rival=str, challenge=str, response=str),
    "premises": dict(dependencies=[str], replacement=str, consequence=str),
    "expansion": dict(blind_spot=str, direction=str, distinguishing_condition=str),
}
EVOLUTION = {
    "strengthen": dict(weak_link=str, evidence_check=str, residual_gap=str),
    "feasibility": dict(constraint=str, feasible_test=str, tradeoff=str),
    "inspiration": dict(borrowed_principle=str, transfer_condition=str, new_prediction=str),
    "combine": dict(interaction=str, added_prediction=str, ablation=str),
    "simplify": dict(removed=str, preserved=str, lost_scope=str),
    "diverge": dict(analogy=str, failure_boundary=str, separating_test=str),
}
STRATEGIES = {**GENERATION, **EVOLUTION}
ASSESS = {
    "decompose": "拆出必要前提，分别发送中立问题再综合核验",
    "full": "对照先例和反例，评议正确性、质量和相对贡献",
    "observation": "将实际读到的观测逐条与必要预测对照",
    "simulation": "模拟正负情形，寻找误报与漏报",
    "recheck": "根据新依据和历史异议复审",
}
REVIEWS = ("review", "full", "observation", "simulation", "recheck", "integrate")


def for_action(action, methods):
    """Use the selection for this branch only. Empty choices ask for a suitable default."""
    available = GENERATION if action == "generate" else EVOLUTION
    return [m for m in methods if m in available]


def check_selection(result):
    if "questions" in result:
        questions = result["questions"]
        require(questions and len({q["question"].strip() for q in questions}) == len(questions),
                "need distinct questions")
    if "methods" in result:
        methods = result["methods"]
        op = result["choice"].split("/")[0]
        require(len(methods) == len(set(methods)), "repeated method")
        if op in {"evolve", "branch"}:
            require("combine" not in methods, "combination needs two parents")
        if op in {"evolve", "combine", "branch", "expand", "route"}:
            if op != "branch":
                target = "generate" if op in {"expand", "route"} else "evolve"
                require(methods == for_action(target, methods), "incompatible methods")
    if "work" in result and "premises" in result["work"]:
        require(result["work"]["premises"]["dependencies"], "missing dependencies")
    if "routes" in result and result["routes"] and isinstance(result["routes"][0], dict):
        routes = result["routes"]
        require(len({route["focus"].strip() for route in routes}) == len(routes) >= 2,
                "need complementary routes")
        for route in routes:
            require(route["methods"] and len(set(route["methods"])) == len(route["methods"]),
                    "choose distinct generation methods")


def start_verification(tx, job, packet, answer):
    research = tx.s["research"]
    target = job["data"]["target"]
    batch = str(job["id"])
    research["investigations"][batch] = dict(
        target=target, job=job["id"], questions=answer["questions"], capacity=0, checks={})
    extend_verification(tx, batch, packet["inputs"]["capacity"])


def extend_verification(tx, batch, capacity):
    record = tx.s["research"]["investigations"][batch]
    first = record["capacity"]
    require(first == len(record["checks"]) and capacity > 0, "unfinished premise checks")
    record["capacity"] = min(first + capacity, len(record["questions"]))
    for index in range(first, record["capacity"]):
        tx.enqueue("reflection", "verify", f"verify/{batch}/{index}", batch=batch, index=index)


def receive_verification(tx, job, answer):
    data = job["data"]
    batch = data["batch"]
    research = tx.s["research"]
    record = research["investigations"][batch]
    index = str(data["index"])
    require(index not in record["checks"], "premise already checked")
    record["checks"][index] = dict(job=job["id"], result=answer)
    if len(record["checks"]) == record["capacity"]:
        target = record["target"]
        jobs = [research["ideas"][target].get("job"), record["job"]]
        jobs += [row["job"] for row in record["checks"].values()]
        receipts = [tx.completed_receipt(n) for n in jobs if n]
        contexts = {item.get("context") for item in receipts}
        if None in contexts or not all(contexts):
            origin = "unknown"
        elif len(contexts) != len(receipts):
            origin = "shared"
        elif all(item.get("provider") == "codex" for item in receipts):
            origin = "separate_codex"
        else:
            origin = "reported_separate"
        record["contexts"] = origin
        tx.enqueue("reflection", "integrate", f"integrate/{batch}/{len(record['checks'])}",
                   batch=batch, target=target,
                   focus="复核各必要前提，区分未知、支持和反证")


def verification_input(record):
    rows = [dict(item, **record["checks"][str(i)]) for i, item in
            enumerate(record["questions"][:record["capacity"]])]
    return dict(checks=rows, unchecked=record["questions"][record["capacity"]:],
                contexts=record["contexts"])
