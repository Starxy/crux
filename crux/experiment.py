"""Paired compute ladder with one frozen input, two ledgers and blinded outputs."""
import json
from pathlib import Path
import secrets

from . import evaluation
from .checkpoints import body
from .config import prepare
from .engine import execute
from .reporting import audit, publish, save
from .review.contracts import digest, read, require, write
from .store import Store

ARMS = ("team", "single")


def create(root, study, provider, points, codex_model=None):
    root = Path(root)
    spec = prepare(study, provider=provider, codex_model=codex_model)
    require(isinstance(points, list) and len(points) >= 2 and
            all(type(x) is int and 2 <= x <= spec["limits"]["max_calls"] for x in points)
            and points == sorted(set(points)), "need increasing call budgets within max_calls, starting at 2+")
    spec["limits"]["max_calls"] = points[-1]
    spec["checkpoints"] = points
    spec["blind_seed"] = secrets.token_hex(16)
    root.mkdir(parents=True, exist_ok=False)
    for arm in ARMS:
        Store.create(root/arm, {**spec, "mode":arm})
    write(root/"protocol.json", {"version":1, "arms":list(ARMS), "spec_hash":digest(spec),
                                 "budgets":points, "limits":spec["limits"]})
    return spec


def specification(root):
    root = Path(root)
    protocol = read(root/"protocol.json")
    require(protocol["version"] == 1 and protocol["arms"] == list(ARMS), "unknown experiment")
    for arm in ARMS:
        with Store(root/arm) as db:
            spec = db.state["spec"]
            require(spec["mode"] == arm and digest({**spec, "mode":"team"}) == protocol["spec_hash"]
                    and spec["checkpoints"] == protocol["budgets"] and spec["limits"] == protocol["limits"]
                    and not db.state.get("expert"), "changed protocol or unmatched arms")
    return {**spec, "mode":"team"}


def _questions(spec, states):
    """Place the private mapping in a different file. Present only one draft per side."""
    seed = spec["blind_seed"]
    mapping, questions, missing = {}, [], []

    def add(kind, left, right):
        pair = [left, right]
        drafts = [body(states[arm], p["selected"]) for arm,p in pair]
        tags = [{"arm":arm, "budget":p["budget"]} for arm,p in pair]
        if None in drafts:
            missing.append({"kind":kind, "conditions":tags, "reason":"no_eligible_proposal"})
            return
        if drafts[0] == drafts[1]:
            missing.append({"kind":kind, "conditions":tags, "reason":"identical_proposals"})
            return
        label = digest([seed, kind, tags])
        if int(label[-1],16) % 2:
            drafts.reverse()
            tags.reverse()
        code = label[:16]
        questions.append({"id":code, "A":drafts[0], "B":drafts[1]})
        mapping[code] = {"kind":kind, "A":tags[0], "B":tags[1]}

    a, b = (states[k]["series"] for k in ARMS)
    for x,y in zip(a,b,strict=True):
        add("matched", ("team",x), ("single",y))
    for arm in ARMS:
        series = states[arm]["series"]
        for lo,hi in zip(series,series[1:]):
            add("scaling", (arm,lo), (arm,hi))
    questions.sort(key=lambda q:q["id"])
    packet = {k:spec[k] for k in ("goal","criteria","constraints","language","domain","sources")}
    packet.update(questions=questions, choices=["A","B","tie","abstain"])
    return packet, mapping, missing


def _write_json(root, name, data):
    save(root/name, json.dumps(data, ensure_ascii=False, indent=2)+"\n")


def compare(root):
    root = Path(root)
    spec = specification(root)
    states, arms = {}, {}
    for arm in ARMS:
        with Store(root/arm) as db:
            verified = audit(db)
            s = states[arm] = db.state
            arms[arm] = {"phase":s["phase"], "stop":s["stop"], "head":verified["head"],
                         "series":s.get("series", []), "used":s["used"], "outstanding":db.unresolved(),
                         "models":verified.get("reported_models", {})}
    done = all(a["phase"] in {"completed","insufficient"} or
               (a["phase"] == "paused" and a["stop"] == "max_calls" and
                len(a["series"]) == len(spec["checkpoints"])) for a in arms.values())
    result = {"phase":"completed" if done else "paused", "evaluated":False,
              "protocol":digest(spec), "budgets":spec["checkpoints"], "arms":arms}
    if done:
        blind, mapping, missing = _questions(spec, states)
        packet_hash = digest(blind)
        _write_json(root,"blind.json",blind)
        _write_json(root,"ballot-template.json",evaluation.template(blind))
        score = evaluation.collect(root,blind,mapping)
        if score["reviewers"]:
            result.update(evaluated=True, assessment=score)
        _write_json(root,"key.json",{"packet_hash":packet_hash, "mapping":mapping})
        result.update(packet_hash=packet_hash, questions=len(mapping), skipped=missing)
    _write_json(root,"comparison.json",result)
    save(root/"comparison.md",evaluation.comparison_page(result))
    return result


def assess(root, paths):
    root = Path(root)
    result = compare(root)
    require(result["phase"] == "completed" and result["questions"], "no blind packet")
    packet = read(root/"blind.json", limit=64*1024*1024)
    key = read(root/"key.json")
    require(digest(packet) == key["packet_hash"] == result["packet_hash"], "changed packet")
    score = evaluation.collect(root,packet,key["mapping"],paths)
    result.update(evaluated=bool(score["reviewers"]), assessment=score)
    _write_json(root,"comparison.json",result)
    save(root/"comparison.md",evaluation.comparison_page(result))
    return score


async def conduct(root, model, progress=None):
    root = Path(root)
    specification(root)
    for arm in ARMS:
        with Store(root/arm) as db:
            if db.unresolved():
                break
            if db.state["phase"] in {"completed","insufficient"} or db.state["stop"] == "max_calls":
                continue
            if db.state["phase"] == "stopped":
                break
        s = await execute(root/arm, model, progress=progress)
        with Store(root/arm) as db:
            publish(db)
        if s["phase"] == "paused" and s["stop"] != "max_calls":
            break
    return compare(root)
