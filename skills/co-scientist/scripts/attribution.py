"""Within-study provenance. A repeated prediction is a warning, not a mechanism test."""
import re
import unicodedata

NUM = re.compile(r"(?<![A-Za-z0-9_])[-+]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?")


def seeds(r, feedback=(), before=None):
    plan = r.get("plan") or {}
    items = {f"plan/{i}": route if isinstance(route, str) else route["focus"]
             for i, route in enumerate(plan.get("routes", []), 1)}
    if plan:
        items["plan"] = " ".join(plan[k] for k in ("question", "constraints", "comparison"))
    items["question"] = r["study"]["goal"]
    items.update({f"scientist/{i}": note for i, note in enumerate(r["study"].get("scientist", []), 1)})
    for row in feedback:
        items["feedback/" + str(row["version"])] = row["result"]["explore"]
    for overview in r["overviews"]:
        if before and overview["job"] >= before:
            continue
        items[f"overview/{overview['job']}"] = overview["result"]["next_test"]
    for decision in r["decisions"]:
        if before and decision["job"] >= before:
            continue
        items[f"decision/{decision['job']}"] = decision["focus"]
    return items


def antecedents(r, key):
    prior = r.get("origins", {}).get(key)
    prior = dict(prior if prior is not None else seeds(r, before=r["ideas"][key].get("job")))
    for other, idea in r["ideas"].items():
        if other < key:
            p = idea["proposal"]
            prior[other] = {k: p[k] for k in ("mechanism", "prediction", "test", "forecasts")}
    return prior


def normalize(text):
    # Retain signs, case and units. Even a one-character change can reverse a prediction.
    return " ".join(unicodedata.normalize("NFC", text).split())


def signature(proposal):
    return tuple(sorted((row["case_id"], row["value"].strip()) for row in proposal["forecasts"]))


def overlaps(proposal, prior):
    signature_now = signature(proposal)
    if not signature_now:
        return []
    values = [value for _, value in signature_now]
    seen = []
    for key, item in prior.items():
        if isinstance(item, dict):
            if signature(item) == signature_now:
                seen.append(key)
        elif len(values) >= 3:
            numbers = NUM.findall(item)
            if any(numbers[i:i+len(values)] == values for i in range(len(numbers) - len(values) + 1)):
                seen.append(key)
    return seen


def classify(r, key):
    item = r["ideas"][key]
    candidate = item["proposal"]
    mechanism = normalize(candidate["mechanism"])
    prior = antecedents(r, key)
    review = next((row["result"]["contribution"] for row in r["reviews"].get(key, [])
                   if "contribution" in row["result"]), {})
    same_values = overlaps(candidate, prior)

    def conclusion(kind, source, basis):
        return dict(kind=kind, source=source, basis=basis, forecast_overlap=same_values,
                    reported=review.get("kind", "unknown"))

    for edge in r["edges"]:
        if edge["pair"][1] == key and edge["relation"] == "duplicate":
            return conclusion("wording", edge["pair"][0], "近邻评审判定为同义")
    for name, text in prior.items():
        if isinstance(text, str) and (mechanism == normalize(text) or
                                     len(mechanism) >= 12 and mechanism in normalize(text)):
            return conclusion("elaboration", name, "较早记录已给出该机制")
    for name, other in prior.items():
        if not isinstance(other, dict):
            continue
        previous = normalize(other["mechanism"])
        if mechanism == previous:
            if all(normalize(candidate[k]) == normalize(other[k]) for k in ("prediction", "test")) and (
                    signature(candidate) == signature(other)):
                return conclusion("wording", name, "机制、预测与检验未变")
            return conclusion("elaboration", name, "沿用机制，补充预测或检验")
        if NUM.sub("#", mechanism) == NUM.sub("#", previous) and NUM.search(mechanism):
            return conclusion("parameter", name, "机制描述仅数值发生变化，需复核其含义")
    if item.get("job") is None or item.get("route") == "scientist":
        return conclusion("supplied", "scientist", "研究者提供的构想")
    if not review:
        return conclusion("uncertain", "none", "缺少独立增量评议")
    origin = review["source"]
    if origin not in prior and origin != "none":
        return conclusion("uncertain", "none", "所称前序出处无法定位")
    if review["kind"] in {"wording", "parameter", "elaboration"} and origin not in prior:
        return conclusion("uncertain", "none", "缺少对应的早期记录")
    if review["kind"] == "new_mechanism" and any(not name.startswith("H") for name in same_values):
        return conclusion("uncertain", same_values[0], "预测序列已经出现，需复核机制增量")
    return conclusion(review["kind"], origin, review["reason"])


def contributions(r):
    return {key: classify(r, key) for key in r["ideas"]}
