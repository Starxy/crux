"""Durable handoffs between proposal, review, proximity, debate and revision."""
from ledger import digest, require
from protocol import make_packet, check_answer, manifest, OWNERS
from tournament import (admitted, arrange, ballot, calculator, pool, rankings, record_round,
                        select_pair)


def new_research(study):
    return dict(study=study, plan=None, ideas={}, reviews={}, edges=[], matches=[],
                decisions=[], overviews=[])


def queue(tx, action, key, **data):
    tx.enqueue(OWNERS[action], action, f"{action}/{key}", **data)


def examine(tx, key):
    r = tx.s["research"]
    queue(tx, "review", key, target=key)
    others = sorted(k for k in r["ideas"] if k < key)
    if others:
        queue(tx, "neighbors", key, target=key, others=others)


def propose(tx, proposal, parents, route, job=None):
    r = tx.s["research"]
    require(all(k in r["ideas"] for k in parents), "unknown parent")
    key = f"H{len(r['ideas']) + 1:06d}"
    require(key not in r["ideas"], "candidate already exists")
    r["ideas"][key] = dict(proposal=proposal, parents=parents, route=route, job=job,
                           revision=tx.s["revision"])
    tx.event("proposal", key=key, job=job, parents=parents, revision=tx.s["revision"])
    examine(tx, key)
    return key


def synopsis(r):
    return {k: {field: item["proposal"][field] for field in ("title", "claim", "prediction")}
            for k, item in r["ideas"].items()}


def evolve(tx, parents, focus):
    r = tx.s["research"]
    require(len(set(parents)) == len(parents) > 0, "distinct parents required")
    for key in parents:
        require(r["reviews"][key][-1]["result"]["verdict"] != "reject", "withdrawn parent")
    queue(tx, "evolve", tx.s["issued"], parents=parents, focus=focus)


def evidence_for_revision(r, parents):
    matches = [m for m in r["matches"] if set(m["pair"]).intersection(parents) and "record" in m]
    return dict(parents={k: r["ideas"][k]["proposal"] for k in parents},
                reviews={k: r["reviews"][k][-1]["result"] for k in parents},
                critiques=[dict(pair=m["pair"], votes=m["votes"]) for m in matches[-4:]])


class Research:
    def __init__(self):
        self.skills = manifest()
        self.graph = calculator("proximity")
        self.replay = calculator("ranking")

    def table(self, r):
        return rankings(r, self.replay)

    def frontier(self, r):
        if not r["edges"] or (r["matches"] and "record" not in r["matches"][-1]):
            return None
        return select_pair(r, self.graph(pool(r)), self.table(r))

    def advance(self, tx):
        s = tx.s
        if "research" not in s:
            s["research"] = new_research(s["config"]["study"])
            queue(tx, "plan", "start")
        if not tx.jobs("ready", "running", "unknown", "failed"):
            self.on_idle(tx)

    def packet(self, tx, job):
        s = tx.s
        action, data, r = job["action"], job["data"], s["research"]
        inputs = dict(study=r["study"])
        if action == "plan" and r["ideas"]:
            inputs["prior"] = synopsis(r)
        elif action == "generate":
            plan = {k: v for k, v in (r["plan"] or {}).items() if k != "routes"}
            inputs.update(route=data["route"], plan=plan, prior=synopsis(r))
            if r["edges"]:
                inputs["families"] = self.graph(pool(r))["families"]
        elif action in ("review", "recheck", "neighbors"):
            key = data["target"]
            inputs["proposal"] = r["ideas"][key]["proposal"]
            if action == "neighbors":
                inputs["others"] = {k: r["ideas"][k]["proposal"] for k in data["others"]}
            if action == "recheck":
                inputs.update(previous=r["reviews"][key][-1]["result"], focus=data["focus"])
        elif action in ("opening", "reply", "vote"):
            match = r["matches"][data["match"] - 1]
            inputs["exhibits"] = ballot(r, match, data.get("order") == "ba")
        elif action == "evolve":
            inputs.update(focus=data["focus"], **evidence_for_revision(r, data["parents"]))
        elif action != "plan":
            inputs.update(self.supervisor_input(tx, job))
        version = 0
        if s["feedback"] and job["role"] not in ("ranking", "proximity"):
            latest = s["feedback"][-1]
            if latest["revision"] == s["revision"]:
                inputs["feedback"] = latest["result"]
                version = latest["version"]
        packet = make_packet(action, inputs, version)
        require(self.skills[job["role"]] == packet["skill_hash"], "installed skill changed")
        return packet

    def accept(self, tx, job, packet, answer):
        check_answer(packet, answer)
        s = tx.s
        action, data, r = job["action"], job["data"], s["research"]
        if action == "plan":
            r["plan"] = answer
            for i, route in enumerate(dict.fromkeys(answer["routes"])):
                if i == 2:
                    break
                queue(tx, "generate", i, route=route)
        elif action in ("generate", "evolve"):
            route = data["route"] if action == "generate" else data["focus"]
            propose(tx, answer, data.get("parents", []), route, job["id"])
        elif action in ("review", "recheck"):
            key = data["target"]
            r["reviews"].setdefault(key, []).append(
                dict(job=job["id"], result=answer, feedback=packet["feedback_version"]))
            tx.event("reviewed", key=key, job=job["id"], verdict=answer["verdict"])
        elif action == "neighbors":
            for edge in answer["edges"]:
                pair = sorted((data["target"], edge["other"]))
                r["edges"].append(dict(pair=pair, score=edge["score"], relation=edge["relation"],
                                       reason=edge["reason"]))
            graph = self.graph(pool(r))
            tx.event("neighbors", target=data["target"], compared=data["others"],
                     families=graph["families"], graph_hash=digest(graph))
        elif action in ("opening", "reply", "vote"):
            record_round(tx, job, answer, self.replay)
        else:
            self.supervisor_result(tx, job, packet, answer)
        # Immediately expose a newly comparable version, even if another route is still busy.
        if action in ("review", "recheck", "neighbors", "vote"):
            pair = self.frontier(r)
            if pair and pair["basis"]["unrated"]:
                arrange(tx, pair)
        if s["phase"] == "running" or s.get("change"):
            self.advance(tx)

    def sample(self, tx):
        r = tx.s.get("research")
        if not r:
            return dict(ideas={}, standings=None, feedback=0)
        ids, aliases = admitted(r)
        return dict(ideas=r["ideas"], eligible=ids, aliases=aliases, standings=self.table(r),
                    reviews=r["reviews"], edges=r["edges"], feedback=len(tx.s["feedback"]),
                    decisions=r["decisions"], overviews=r["overviews"])
