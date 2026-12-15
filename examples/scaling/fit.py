"""Offline fixture. Fit finite model families to the observed rows, never to the answer file."""
import csv
import itertools
from functools import lru_cache
from statistics import mean


def features(kind, x, y, *counts):
    if counts:
        n, m = counts
        return [(x+y)/2, x if n > m else y if m > n else (x+y)/2,
                (x*n+y*m)/(n+m)][kind],
    return [(x, y), (x+y, min(x, y)), (x, y, min(x, y))][kind]


def predict(kind, parameters, values):
    return parameters[0] + sum(a*b for a, b in zip(parameters[1:], features(kind, *values), strict=True))


@lru_cache(maxsize=12)
def fit(text, kind):
    data = [list(map(int, row)) for row in list(csv.reader(text.splitlines()))[1:]]
    size = 1 + len(features(kind, *data[0][:-1]))

    def loss(p):
        return mean(abs(predict(kind, p, x) - y) for *x, y in data)

    p = min(itertools.product(range(-1, 5), repeat=size), key=loss)
    return loss(p), p


def hypothesis(study, kind):
    observed = study["sources"]["observations"]
    loss, params = fit(observed, kind)
    basis = (["等权平均", "多数群体，平票取均值", "按人数加权"] if "n,m" in observed else
             ["a 和 b", "总和与两者较小值", "a、b 和两者较小值"])
    forecasts = []
    for key, row in study["cases"].items():
        values = [int(pair.split("=")[1]) for pair in row.split(", ")]
        forecasts.append(dict(case_id=key, value=f"{predict(kind, params, values):.8g}"))
    return dict(title=basis[kind], claim=f"训练 MAE {loss:.4g}", prediction="见逐项预测",
                mechanism=f"以 {basis[kind]} 为自变量的线性式，截距和系数为 {params}",
                test="用有相同总量和不同分配的独立样本比较", falsifier="超出预定误差容限",
                limitations="仅在预设函数族和系数网格上拟合", forecasts=forecasts,
                evidence=[dict(source="observations", quote=observed.splitlines()[0], support="观测字段")])


def synthetic(rule):
    if rule["type"] == "object":
        return {k: synthetic(v) for k, v in rule["properties"].items()}
    if rule["type"] == "array":
        return []
    if "enum" in rule:
        return rule["enum"][0]
    return "受控数值夹具，无模型评议"


class TrainingFit:
    """Identical training criteria across arms. Non-numeric work is explicitly scripted."""
    name = "fixture"

    def __init__(self):
        self.count = 0

    async def complete(self, packet):
        self.count += 1
        action, data = packet["action"], packet["inputs"]
        study = data["study"]
        answer = synthetic(packet["schema"])
        observed = study["sources"]["observations"]
        if action == "plan":
            answer.update(risks=["预设模型空间有限"],
                          routes=[dict(focus=focus, methods=["expansion"]) for focus in ("linear", "pool")])
        elif action in {"generate", "evolve", "single"}:
            if action == "single":
                known = min(data["round"], 3)
                kind = min(range(known), key=lambda i: fit(observed, i)[0])
            elif action == "evolve":
                kind = 2
            else:
                kind = {"linear": 0, "pool": 1}.get(data["route"], 2)
            answer.update(hypothesis(study, kind))
        elif action == "review":
            answer.update(issue="scope", severity="minor", verdict="admit")
            answer["contribution"].update(kind="uncertain", source="none")
        elif action == "neighbors":
            answer["edges"] = [dict(other=k, score=4, relation="contrast", reason="对配对输入比较")
                               for k in data["others"]]
        elif action == "vote":
            losses = [float(data["exhibits"][k]["proposal"]["claim"].split()[-1]) for k in "AB"]
            answer.update(vote="tie" if losses[0] == losses[1] else "AB"[losses.index(min(losses))],
                          reason="训练集绝对误差较小或相同")
        elif action == "decide":
            leaders = data["progress"]["leaders"]
            parent = f"evolve/{leaders[0]}" if leaders else ""
            if len(data["proposals"]) < 3 and parent in data["choices"]:
                answer.update(choice=parent, methods=["strengthen"])
            elif len(data["proposals"]) < 3 and "expand" in data["choices"]:
                answer.update(choice="expand", methods=["expansion"])
            else:
                answer.update(choice="finish")
        elif action == "overview":
            answer.update(experts=[dict(specialty="数值建模", question="系数网格是否充分",
                                        conflict_check="排除出题者", person="none", source="none")])
        elif action not in {"feedback", "reply", "opening"}:
            raise ValueError(f"unplanned fixture step: {action}")
        if "uptake" in answer:
            answer["uptake"].update(disposition="irrelevant", reason="固定拟合顺序", effect="无")
        return answer, dict(provider=self.name, context=f"example-{self.count}")
