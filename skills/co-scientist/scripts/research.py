"""Durable handoffs between proposal, review, proximity, debate and revision."""
from attribution import antecedents, contributions, seeds
from budget import defer, match_cost, premise_capacity, proposal_cost, reservations, review_cost
from evidence import (blocked, carry_checks, counterevidence, necessary, observed_calculation, open_issues,
                      premise_review, requested, source_coverage, source_gap, task_type)
from memory import context, for_worker, prior_overview
from outcomes import track
from library import attach_search, confirm_leads
from ledger import digest, require
from methods import (REVIEWS, extend_verification, for_action, receive_verification, start_verification,
                     verification_input)
from protocol import make_packet, check_answer, manifest, OWNERS
from tournament import (admitted, anonymous, arrange, ballot, calculator, challenges, paused_comparisons, pool,
                        rankings, record_round, revision_targets, select_pair)


def new_research(study, previous=None):
    old = previous or {}
    pending = set(old.get("pending_clearance", []))
    if old.get("holds"):
        pending.add("plan")
        pending.update(h["target"] for h in old["holds"] if h.get("target"))
    return dict(study=study, plan=None, routes_open=False, pending_ideas=list(old.get("pending_ideas", [])),
                pending_clearance=sorted(pending),
                ideas=dict(old.get("ideas", {})), reviews={}, edges=[], matches=[],
                decisions=[], overviews=[], investigations={}, requirements=requested(study), holds=[],
                searches={}, deferred=[], prior_checks=carry_checks(old), origins=dict(old.get("origins", {})),
                suggestions=dict(old.get("suggestions", {})), scientists=list(old.get("scientists", [])),
                withdrawn=dict(old.get("withdrawn", {})), interventions=list(old.get("interventions", [])))


def queue(tx, action, key, **data):
    tx.enqueue(OWNERS[action], action, f"{action}/{key}", **data)


def schedule_proposal(tx, name, **data):
    r = tx.s["research"]
    cost = proposal_cost(r)
    if not r["ideas"] and not any(job["action"] in ("generate", "evolve")
                                  for job in tx.jobs("running", "ready")):
        cost -= 1
    if reservations(tx)["free"] < cost:
        defer(tx, "generate", str(name), cost, **data)
    else:
        queue(tx, "generate", name, **data)


def launch_routes(tx, *, initial=True):
    """Open the queue only after the plan and any initial source checks have settled."""
    r = tx.s["research"]
    r["routes_open"] = True
    for key in sorted(r["ideas"]):
        examine(tx, key)
    for key in r["pending_ideas"]:
        schedule_proposal(tx, f"scientist/{key}", route=r["suggestions"][key])
    r["pending_ideas"].clear()
    if initial:
        for i, route in enumerate(r["plan"]["routes"][:2]):
            schedule_proposal(tx, i, route=route["focus"], methods=route["methods"],
                              initial=sorted(r["ideas"]))


def settle_search(tx, job, answer):
    s = tx.s
    r, data = s["research"], job["data"]
    if job["action"] == "discover":
        key = str(job["id"])
        leads = {f"L{i}": lead for i, lead in enumerate(answer["leads"], 1)}
        batch = dict(job=job["id"], queries=answer["queries"], limits=answer["limitations"],
                     leads=leads, initial=data["initial"])
        r["searches"][key] = batch
        if leads:
            queue(tx, "confirm", key, batch=key)
            return
        records = []
    else:
        batch = r["searches"][data["batch"]]
        records = confirm_leads(tx, batch, job["id"], answer["checks"])
    updated = attach_search(r["study"], batch, records)
    tx.event("search", job=batch["job"], confirmed=len(records), leads=len(batch["leads"]))
    if batch["initial"]:
        r["study"] = updated
        r["source_gap"] = source_gap(r)
        if not r["source_gap"]:
            launch_routes(tx)
    elif updated.get("sources", {}) != r["study"].get("sources", {}):
        # A new body of evidence needs a clean table and fresh assessments.
        s.setdefault("history", []).append(dict(revision=s["revision"], research=r))
        s["revision"] += 1
        fresh = s["research"] = new_research(updated, r)
        fresh.update(plan=r["plan"], requirements=r["requirements"])
        launch_routes(tx, initial=False)
    else:
        r["study"] = updated


def examine(tx, key):
    r = tx.s["research"]
    if key in r["withdrawn"]:
        return
    others = sorted(k for k in r["ideas"] if k < key)
    cost = review_cost(r) + bool(others)
    if reservations(tx)["free"] < cost:
        defer(tx, "review", key, cost)
        return
    queue(tx, "review", key, target=key)
    if others:
        queue(tx, "neighbors", key, target=key, others=others)


def propose(tx, proposal, parents, route, job=None):
    r = tx.s["research"]
    require(all(k in r["ideas"] for k in parents), "unknown parent")
    key = f"H{len(r['ideas']) + 1:06d}"
    require(key not in r["ideas"], "candidate already exists")
    visible = for_worker(tx.s)
    r["origins"][key] = seeds(visible["research"],
                              [f for f in visible["feedback"] if f["revision"] == tx.s["revision"]],
                              candidate=proposal)
    if prior := prior_overview(visible):
        for field in ("conclusion", "next_test"):
            origin = f"R{prior['revision']}/overview/{prior['job']}/{field}"
            r["origins"][key][origin] = prior["result"][field]
    r["ideas"][key] = dict(proposal=proposal, parents=parents, route=route, job=job,
                           revision=tx.s["revision"])
    tx.event("proposal", key=key, job=job, parents=parents, revision=tx.s["revision"])
    if r["routes_open"]:
        examine(tx, key)
    return key


def synopsis(r):
    return {k: {field: item["proposal"][field] for field in ("title", "claim", "prediction")}
            for k, item in r["ideas"].items()}


def evolve(tx, parents, focus, methods=(), name=None, *, decision=None, leaders=None):
    r = tx.s["research"]
    require(tx.s["config"].get("ablate") != "evolution", "revision disabled in this control")
    require(len(set(parents)) == len(parents) > 0, "distinct parents required")
    require(set(parents) <= set(revision_targets(r)), "unavailable parent")
    selected = for_action("evolve", methods) or ["strengthen"]
    if len(parents) > 1 and "combine" not in selected:
        selected.append("combine")
    data = dict(parents=parents, focus=focus, methods=selected)
    if decision:
        data["selection"] = dict(job=decision["job"], reason=decision["reason"],
                                 leaders={k: leaders[k] for k in parents if k in leaders})
    queue(tx, "evolve", name or tx.s["issued"], **data)


def evidence_for_revision(r, parents):
    return dict(parents={k: r["ideas"][k]["proposal"] for k in parents},
                parent_checks=carry_checks(r, parents),
                reviews={k: r["reviews"][k][-1]["result"] for k in parents})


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

    def automatic_match(self, tx):
        r = tx.s["research"]
        if paused_comparisons(r):
            return
        pair = self.frontier(r)
        if not pair or not pair["basis"]["unrated"]:
            return
        cost = match_cost(pair)
        if reservations(tx)["free"] < cost:
            defer(tx, "compare", "/".join(pair["pair"]), cost)
            return
        r["deferred"] = [i for i in r["deferred"] if i["action"] != "compare"]
        arrange(tx, pair)

    def resume_deferred(self, tx):
        r = tx.s["research"]
        for entry in list(r["deferred"]):
            if entry["action"] == "compare" or reservations(tx)["free"] < entry["cost"]:
                continue
            r["deferred"].remove(entry)
            name, action = entry["subject"], entry["action"]
            if action == "generate":
                schedule_proposal(tx, name, **entry["data"])
            elif action == "review":
                examine(tx, name)
            elif action == "verify":
                extend_verification(tx, name, reservations(tx)["free"] - 1)
            else:
                queue(tx, action, name, **entry["data"])
            tx.event("resumed_work", action=action, subject=name)
        if any(d["action"] == "compare" for d in r["deferred"]):
            self.automatic_match(tx)

    def advance(self, tx):
        s = tx.s
        if "research" not in s:
            s["research"] = new_research(s["config"]["study"])
            queue(tx, "plan", "start")
        if not tx.jobs("ready", "running", "unknown", "failed"):
            if s["research"]["deferred"]:
                self.resume_deferred(tx)
            if not tx.jobs("ready") and s["issued"] < s["limit"]:
                self.on_idle(tx)

    def packet(self, tx, job):
        s = for_worker(tx.s)
        action, data, r = job["action"], job["data"], s["research"]
        inputs = dict(study=dict(r["study"], requirements=r["requirements"]))
        if r["plan"]:
            rules = {k: r["plan"][k] for k in ("constraints", "comparison", "risks")}
            if job["role"] == "ranking":
                # Preserve the original source text. Strip attribution from instructions.
                names = [row["reviewer"] for row in r["scientists"]]
                study = {k: v if k in {"sources", "cases"} else anonymous(v, names)
                         for k, v in r["study"].items() if k not in {"searches", "scientist"}}
                inputs["study"] = dict(study, plan=anonymous(rules, names), requirements=r["requirements"])
            else:
                inputs["plan"] = rules
            if kind := task_type(r["study"], r["plan"]):
                inputs["study"]["task_type"] = kind
        if r["withdrawn"] and action in ("plan", "generate", "evolve", "discover", "feedback", "decide",
                                          "overview", "review", "recheck"):
            inputs["withdrawn"] = r["withdrawn"]
        if action == "plan" and r["ideas"]:
            inputs["prior"] = synopsis(r)
        elif action == "discover":
            inputs.update(queries=data["queries"], prior=synopsis(r))
        elif action == "confirm":
            batch = r["searches"][data["batch"]]
            leads = {k: {f: v for f, v in row.items() if f not in {"use", "quote"}} for k, row in batch["leads"].items()}
            inputs = dict(study={"resources": r["study"].get("resources", {})}, leads=leads)
        elif action == "generate":
            prior = synopsis(r)
            if "initial" in data:
                prior = {k: prior[k] for k in data["initial"]}
            inputs.update(route=data["route"], prior=prior, methods=data.get("methods") or ["expansion"])
            if "focus" in data:
                inputs["focus"] = data["focus"]
            if r["edges"] and "initial" not in data:
                inputs["families"] = self.graph(pool(r))["families"]
        elif action == "verify":
            batch = r["investigations"][data["batch"]]
            question = batch["questions"][data["index"]]["question"]
            materials = {k: v for k, v in r["study"].items() if k in ("sources", "resources")}
            inputs = dict(study=materials, question=question)
        elif action in (*REVIEWS, "neighbors", "decompose"):
            key = data["target"]
            inputs["proposal"] = r["ideas"][key]["proposal"]
            if action != "neighbors" and (issues := open_issues(r, key)):
                inputs["open_issues"] = issues
            if action != "neighbors" and (adverse := counterevidence(r, key)):
                inputs["counterevidence"] = adverse
            if action in ("review", "full", "observation", "integrate", "recheck"):
                inputs["source_coverage"] = source_coverage(r["study"])
            if action == "review":
                inputs["antecedents"] = antecedents(r, key)
                inputs["scientist_reviews"] = [row for row in r["scientists"] if row["target"] == key]
            if action == "recheck":
                inputs["challenges"] = challenges(r, key)
            if action == "neighbors":
                inputs["others"] = {k: r["ideas"][k]["proposal"] for k in data["others"]}
            if action not in ("neighbors", "review"):
                inputs.update(previous=r["reviews"][key][-1]["result"], focus=data["focus"])
            if action == "decompose":
                inputs["capacity"] = premise_capacity(tx)
                if pending := premise_review(r, key)["pending"]:
                    inputs["pending_premises"] = pending
            if action == "integrate":
                inputs.update(verification_input(r["investigations"][data["batch"]]))
        elif action in ("opening", "reply", "vote"):
            match = r["matches"][data["match"] - 1]
            inputs["exhibits"] = ballot(r, match, data.get("order") == "ba")
        elif action == "evolve":
            inputs.update(focus=data["focus"], methods=data["methods"],
                          **evidence_for_revision(r, data["parents"]))
            if "selection" in data:
                inputs["selection"] = data["selection"]
        elif action != "plan":
            inputs.update(self.supervisor_input(tx, job))
        if action in ("confirm", "verify"):
            inputs["material_limits"] = r["plan"].get("material_limits", [])
        if r["overviews"] and action in ("generate", "decide", "evolve", "feedback", "recheck"):
            inputs["overview"] = r["overviews"][-1]
        if "overview" not in inputs and action in ("generate", "evolve", "decide", "recheck"):
            if previous := prior_overview(s):
                inputs["prior_overview"] = previous
        memory = context(s, job, inputs.get("reviews"))
        if memory:
            inputs["memory"] = memory
            if action in ("decide", "feedback", "overview", "evolve"):
                field = "critiques" if action == "evolve" else "matches"
                inputs[field] = []
                for record in memory["records"]:
                    body = record["body"]
                    if (record["kind"] == "match" and record["revision"] == s["revision"]
                            and "pair" in body):
                        inputs[field].append(body)
                        record["body"] = {"see": field, "match": body["id"]}
                inputs[field].sort(key=lambda m: m["id"])
        version = 0
        if action not in ("verify", "confirm") and s["feedback"] and job["role"] not in ("ranking", "proximity"):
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
        if answer.get("safety") == "hold":
            reason = answer.get("risks") or [answer.get("objection", f"核对 {action} 任务的授权与范围")]
            target = data.get("target")
            if action == "verify":
                target = r["investigations"][data["batch"]]["target"]
            hold = dict(job=job["id"], target=target, reasons=reason)
            r["holds"].append(hold)
            s["phase"] = "needs_review"
            tx.event("safety_hold", **hold)
        if r["holds"] and (answer.get("safety") == "hold" or action != "vote"):
            # The ledger retains the reply for audit. Never promote quarantined work.
            # Other votes already in flight may settle as excluded, without scoring.
            if s.get("change"):
                self.advance(tx)
            return
        if action in {"plan", "review"}:
            cleared = "plan" if action == "plan" else data["target"]
            if cleared in r["pending_clearance"]:
                r["pending_clearance"].remove(cleared)
        if action == "plan":
            r["plan"] = answer
            r["requirements"] = requested(r["study"], answer)
            if not r["holds"]:
                if answer["queries"] or source_gap(r):
                    search = dict(queries=answer["queries"], initial=True)
                    if reservations(tx)["free"] >= 2:
                        queue(tx, "discover", "plan", **search)
                    else:
                        defer(tx, "discover", "plan", 2, **search)
                else:
                    launch_routes(tx)
        elif action in ("discover", "confirm"):
            settle_search(tx, job, answer)
        elif action in ("generate", "evolve"):
            route = data["route"] if action == "generate" else data["focus"]
            propose(tx, answer, data.get("parents", []), route, job["id"])
        elif action == "decompose":
            start_verification(tx, job, packet, answer)
        elif action == "verify":
            receive_verification(tx, job, answer)
        elif action in REVIEWS:
            key = data["target"]
            row = dict(job=job["id"], method=action, result=answer, feedback=packet["feedback_version"])
            if action == "integrate":
                batch = row["batch"] = data["batch"]
                checks = r["investigations"][batch]
                untested = len(checks["questions"]) - len(checks["checks"])
                if untested and answer["verdict"] != "reject" and not r["holds"]:
                    # One remaining premise plus a fresh synthesis. Never repeat successful checks.
                    defer(tx, "verify", batch, 2, target=key, remaining=untested)
            if action == "simulation":
                receipt = tx.completed_receipt(job["id"])
                row["run_observed"] = observed_calculation(answer, receipt)
            r["reviews"].setdefault(key, []).append(row)
            tx.event("reviewed", key=key, job=job["id"], method=action, verdict=answer["verdict"])
            done = {row["method"] for row in r["reviews"][key]}
            if "integrate" in done:
                done.add("decompose")
            if not r["holds"] and answer["verdict"] != "reject":
                for method in necessary(r):
                    if method not in done:
                        queue(tx, method, f"required/{key}", target=key, focus="核查入赛所需依据")
                        break
        elif action == "neighbors":
            for edge in answer["edges"]:
                pair = sorted((data["target"], edge["other"]))
                r["edges"].append(dict(pair=pair, score=edge["score"], relation=edge["relation"],
                                       reason=edge["reason"]))
            graph = self.graph(pool(r))
            r["families"] = graph["families"]
            tx.event("neighbors", target=data["target"], compared=data["others"],
                     families=graph["families"], graph_hash=digest(graph))
        elif action in ("opening", "reply", "vote"):
            record_round(tx, job, answer, self.replay)
        else:
            self.supervisor_result(tx, job, packet, answer)
        if action in (*REVIEWS, "neighbors", "vote", "generate", "evolve"):
            track(r, job["id"], self.table(r))
        # Immediately expose a newly comparable version, even if another route is still busy.
        if not r["holds"] and action in (*REVIEWS, "neighbors", "vote"):
            self.automatic_match(tx)
        if s["phase"] == "running" or s.get("change"):
            self.advance(tx)

    def sample(self, tx):
        r = tx.s.get("research")
        if not r:
            return dict(ideas={}, standings=None, feedback=0)
        ids, aliases = admitted(r)
        return dict(ideas=r["ideas"], eligible=ids, blocked=blocked(r), aliases=aliases, standings=self.table(r),
                    reviews=r["reviews"], edges=r["edges"], contributions=contributions(r),
                    feedback=len(tx.s["feedback"]),
                    decisions=r["decisions"], overviews=r["overviews"])
