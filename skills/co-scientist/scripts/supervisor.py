"""Research choices are model decisions. The coordinator checks prerequisites and accounts for work."""
from collections import Counter

from budget import match_cost, proposal_cost, reservations, review_cost
from evidence import blocked, premise_review, validate_requirements
from ledger import digest, require
from protocol import EVIDENCE, check_answer, make_packet, schema
from outcomes import research_stats
from memory import entries, for_worker, recall
from methods import ASSESS
from predictions import contrasts
from policy import propose_action, selection, weights as role_weights
from research import Research, evolve, launch_routes, new_research, propose, queue, schedule_proposal, synopsis
from tournament import admitted, arrange, contenders, latest_games, pool


def progress(r, table):
    reviews = {k: rows[-1]["result"]["verdict"] for k, rows in r["reviews"].items()}
    routes = {}
    for key, item in r["ideas"].items():
        route = item["route"]
        stats = routes.setdefault(route, Counter())
        stats["ideas"] += 1
        stats[reviews.get(key, "pending")] += 1
        stats["rated"] += int(any(row["id"] == key for g in table["groups"] for row in g))
    return dict(candidates=len(r["ideas"]), reviews=sum(len(rows) for rows in r["reviews"].values()),
                verdicts=dict(Counter(reviews.values())), pairs=len(r["edges"]),
                games=len(r["matches"]), coverage=table["coverage"], leaders=contenders(table),
                unsettled=sum(m.get("outcome", {}).get("status") in {"abstain", "disputed"}
                              for m in latest_games(r).values()), routes=routes,
                **research_stats(r, table))


FORMAL = {
    "review": dict(target=str, reviewer=str, expertise=str, conflict=str,
                   recommendation=("endorse", "revise", "reject", "abstain"),
                   comment=str, change_if=str, evidence=EVIDENCE),
    "withdraw": dict(target=str, reason=str),
    "restore": dict(target=str, reason=str),
}


def check_scientist(research, study, update):
    require(not ("restore" in update and "withdraw" in update), "conflicting actions")
    for op in FORMAL.keys() & update.keys():
        item = update[op]
        packet = dict(action=op, inputs=dict(study=study), schema=schema(FORMAL[op]))
        check_answer(packet, item)
        key = item["target"]
        require(key in research["ideas"], "unknown research version")
        if op != "review":
            require((op == "restore") == (key in research["withdrawn"]), "invalid withdrawal status")


def apply_scientist(r, update, revision):
    if "review" in update:
        r["scientists"].append(dict(update["review"], revision=revision))
    for op in ("withdraw", "restore"):
        if op in update:
            key = update[op]["target"]
            entry = dict(update[op], action=op, revision=revision)
            r["interventions"].append(entry)
            if op == "withdraw":
                r["withdrawn"][key] = entry
            else:
                del r["withdrawn"][key]


def with_settled_sources(study, current):
    """Reconcile an intervention with retrieval that finished while the queue drained."""
    if "searches" not in current:
        return study
    sources = dict(study.get("sources", {}))
    for key, text in current.get("sources", {}).items():
        require(sources.setdefault(key, text) == text, "new material collides with an existing source")
    return dict(study, sources=sources, catalog=current["catalog"], searches=current["searches"])


def current_feedback(s):
    return s["feedback"][-1] if s["feedback"] and s["feedback"][-1]["revision"] == s["revision"] else None


def check_study(study):
    require(isinstance(study, dict) and set(study) <= {
        "goal", "criterion", "cases", "sources", "requirements", "resources"}, "unexpected study fields")
    validate_requirements(study)
    for k in ("goal", "criterion"):
        require(isinstance(study.get(k), str) and study[k].strip(), f"missing {k}")
    for k in ("cases", "sources", "resources"):
        check_mapping(study.get(k, {}), k)


def check_mapping(value, name):
    require(isinstance(value, dict) and all(
        isinstance(k, str) and k.strip() and isinstance(v, str) and v.strip() for k, v in value.items()
    ), f"{name} needs non-empty text keys and values")


class Supervisor(Research):
    def select(self, tx, ready, active):
        r = tx.s["research"]
        stats = progress(r, self.table(r))
        backlog = Counter(j["role"] for j in ready)
        busy = Counter(j["role"] for j in active)
        # Do not leave a new version waiting behind exploration. Age prevents starvation.
        weights = role_weights(stats, backlog)

        def priority(job):
            role = job["role"]
            return (weights[role] - busy[role] + (ready[-1]["id"] - job["id"]) / 4, -job["id"])

        job = max(ready, key=priority)
        slots = tx.s["workers"] - len(active)
        return job, dict(backlog=backlog, active=busy, weights=weights, priority=priority(job)[0],
                         free_slots=slots, competition=len(ready) > slots, budget=reservations(tx),
                         remaining=tx.s["limit"] - tx.s["issued"], progress=stats)

    def on_idle(self, tx):
        s = tx.s
        r = s["research"]
        stats = progress(r, self.table(r))
        last = current_feedback(s)
        if s["limit"] - s["issued"] == 1:
            queue(tx, "overview", s["issued"], reason="last call")
        elif (s["config"].get("ablate") != "meta-review" and stats["reviews"] >= 2 and
                (not last or last["games"] < stats["games"] or last["reviews"] + 2 <= stats["reviews"])):
            queue(tx, "feedback", s["issued"])
        elif s["limit"] - s["issued"] == 2:
            queue(tx, "overview", s["issued"], reason="remaining calls")
        else:
            queue(tx, "decide", s["issued"])

    def capacity(self, tx, spendable, concurrent):
        active = tx.jobs("running")
        slots = tx.s["workers"] - len(active)
        reserve = 4 if concurrent else 0
        return min(slots, max(0, spendable - reserve) // proposal_cost(tx.s["research"]))

    def choices(self, tx, remaining, concurrent=False):
        r = tx.s["research"]
        table = self.table(r)
        # Reserve one call for synthesis. Only offer optional work that can reach a
        # review (and in the case of a match, both votes) before that reservation.
        ablate = tx.s["config"].get("ablate")
        options = {}
        if not r["routes_open"] and r.get("source_gap"):
            if remaining >= 3:
                options["discover"] = "根据失败原因在原授权范围内改查原文。用 focus 写新的定位或查询"
            if remaining >= 1 + review_cost(r) + (0 if r["ideas"] else 1):
                options["provisional"] = "现有资料仍可做条件分析。启动原计划，保留证据要求，未满足时不能入赛"
            options["finish"] = "说明缺少的材料、实查结果和可行的下一项核对"
            return options
        if remaining >= 2 and (not r["decisions"] or r["decisions"][-1]["choice"] != "recall"):
            options["recall"] = "focus 填记录编号或主题，回查一份原始记录或一组相关依据后再决策"
        if ablate != "meta-review" and remaining >= 3 and r["ideas"] and (not r["overviews"] or
                r["overviews"][-1].get("size") != len(r["ideas"])):
            options["survey"] = "先综合证据、知识边界和少数意见，再据此检查遗漏方向"
        cost = proposal_cost(r)
        if remaining >= 3 + (1 + review_cost(r)) * len(r["ideas"]):
            options["discover"] = "用 focus 指定关键问题，检索并复核新资料。新增依据后复审原候选"
        if remaining >= 1 + cost:
            options["expand"] = "探查遗漏的机制或边界"
            used = {item["route"] for item in r["ideas"].values()}
            used.update(j["data"]["route"] for j in tx.jobs("running", "ready")
                        if j["action"] == "generate")
            for i, route in enumerate(r["plan"]["routes"], 1):
                if route["focus"] not in used:
                    options[f"route/{i}"] = route["focus"]
        if self.capacity(tx, remaining - 1, concurrent) >= 2:
            options["batch"] = "依预算和空位并行安排不同生成路线" + ("" if ablate == "evolution" else "或单父项演化")
        if concurrent:
            return {k: v for k, v in options.items() if k.startswith("route/") or k in {"expand", "batch"}} | {
                "wait": "等待在途结果，保留资源，不重复发起同一决策"}
        ids, duplicates = admitted(r)
        leaders = contenders(table)
        last = current_feedback(tx.s)
        for key, rows in r["reviews"].items():
            row = rows[-1]
            if (ablate != "evolution" and remaining >= 1 + cost and key not in duplicates
                    and row["result"]["verdict"] != "reject"):
                reason = "依据竞争者的异议改进组内领先版本" if key in leaders else "修订关键缺陷"
                options[f"evolve/{key}"] = reason
                if remaining >= 1 + 2 * cost and last and key in leaders and tx.s["workers"] > 1:
                    options[f"branch/{key}"] = "并行修订领先版本和探索反馈指出的不同方向"
            if remaining >= 2:
                for method, purpose in ASSESS.items():
                    if method != "decompose" or remaining >= 4:
                        options[f"{method}/{key}"] = purpose
        for m in r["matches"][-4:]:
            if ablate != "evolution" and remaining >= 1 + cost and set(m["pair"]) <= set(ids):
                options["combine/" + "/".join(m["pair"])] = "结合双方各自解释的现象并加入拆分对照"
        pair = self.frontier(r)
        if pair and remaining >= 1 + match_cost(pair):
            options["compare"] = "补充尚未覆盖的比较"
        options["finish"] = "依据充分或后续必须补充观测时，综合交付并说明限制"
        return options

    def supervisor_input(self, tx, job):
        s, action = for_worker(tx.s), job["action"]
        r = s["research"]
        table = self.table(r)
        info = dict(plan=r["plan"], deferred=r["deferred"], blocked=blocked(r), proposals=synopsis(r), progress=progress(r, table),
                    reviews={key: rows[-1]["result"] for key, rows in r["reviews"].items()},
                    previous_decisions=r["decisions"][-3:])
        if r.get("investigations"):
            info["pending_premises"] = {key: items for key in r["ideas"] if key not in r["withdrawn"]
                                        and (items := premise_review(r, key)["pending"])}
        if predictions := contrasts(r):
            info["predictions"] = predictions
        if r.get("source_gap"):
            info["source_gap"] = r["source_gap"]
        if action == "decide":
            remaining = s["limit"] - s["issued"] - 1
            if "recall" in job["data"]:
                focus = job["data"]["recall"].strip()
                exact = any(row["id"] == focus for row in entries(s))
                info["requested_records"] = recall(s, record=focus) if exact else recall(s, query=focus)
            concurrent = bool(job["data"].get("concurrent"))
            free = reservations(tx)["free"]
            active = tx.jobs("running")
            allocation = dict(concurrent=concurrent, free_slots=s["workers"] - len(active),
                              max_batch=self.capacity(tx, free, concurrent),
                              parents=[key for key, rows in r["reviews"].items()
                                       if rows[-1]["result"]["verdict"] != "reject"
                                       and key not in r["withdrawn"]],
                              in_flight=[j["action"] for j in active], committed=remaining - free)
            if s["config"].get("ablate") == "evolution":
                allocation["parents"] = []
            info.update(choices=self.choices(tx, free + 1, concurrent), allocation=allocation,
                        remaining_after_this_call=remaining, continued=bool(s.get("continued")),
                        next_pair=self.frontier(r),
                        families=self.graph(pool(r))["families"] if r["ideas"] else [])
            info["predecision"] = propose_action(r, info, free)
            if not allocation["parents"]:
                info["predecision"]["methods"].pop("evolve", None)
        elif action == "overview":
            info.update(standings=table, proposals=r["ideas"], reason=job["data"]["reason"],
                        aliases=admitted(r)[1])
        return info

    def supervisor_result(self, tx, job, packet, answer):
        s, action = tx.s, job["action"]
        r = s["research"]
        if action == "feedback":
            stats = packet["inputs"]["progress"]
            item = dict(version=len(s["feedback"]) + 1, revision=s["revision"], job=job["id"],
                        result=answer, games=stats["games"], reviews=stats["reviews"])
            s["feedback"].append(item)
            tx.event("feedback", version=item["version"], revision=s["revision"],
                     job=job["id"], content_hash=digest(answer))
        elif action == "decide":
            inputs = packet["inputs"]
            concurrent = inputs["allocation"]["concurrent"]
            current = self.choices(tx, reservations(tx)["free"] + 1, concurrent)
            stale = answer["choice"] not in current or bool(s.get("change"))
            if answer["choice"] == "batch":
                stale |= len(answer["batch"]) > self.capacity(tx, reservations(tx)["free"], concurrent)
            suggested = inputs["predecision"]["suggested"]
            record = dict(answer, job=job["id"], feedback=packet["feedback_version"],
                          suggested=suggested, followed=suggested == answer["choice"],
                          concurrent=concurrent, superseded=stale)
            r["decisions"].append(record)
            if not stale:
                s["continued"] = False
            act, *keys = answer["choice"].split("/")
            if stale or act == "wait":
                record["scheduled"] = []
                tx.event("decision", **record)
                return
            earlier = {j["id"] for j in tx.jobs("ready")}
            if act == "batch":
                for i, task in enumerate(answer["batch"]):
                    name = f"batch/{job['id']}/{i}"
                    if task["kind"] == "generate":
                        schedule_proposal(tx, name, route=task["focus"], methods=selection(task, inputs, "generate"))
                    else:
                        evolve(tx, [task["target"]], task["focus"], selection(task, inputs, "evolve"), name)
            elif act == "route":
                route = r["plan"]["routes"][int(keys[0])-1]
                schedule_proposal(tx, f"route/{job['id']}", route=route["focus"], focus=answer["focus"],
                                  methods=answer["methods"] or route["methods"])
            elif act == "recall":
                queue(tx, "decide", s["issued"], recall=answer["focus"])
            elif act == "survey":
                queue(tx, "overview", job["id"], reason=answer["focus"], stage="intermediate")
            elif act == "discover":
                queue(tx, "discover", job["id"], queries=[answer["focus"]], initial=not r["routes_open"])
            elif act == "provisional":
                launch_routes(tx)
            elif act == "expand":
                queue(tx, "generate", f"expand/{job['id']}", route=answer["focus"],
                      methods=selection(answer, inputs, "generate"))
            elif act in ASSESS:
                queue(tx, act, job["id"], target=keys[0], focus=answer["focus"])
            elif act in ("evolve", "combine", "branch"):
                evolve(tx, keys, answer["focus"], selection(answer, inputs, "evolve"))
                if act == "branch":
                    queue(tx, "generate", f"branch/{job['id']}", route=current_feedback(s)["result"]["explore"],
                          methods=selection(answer, inputs, "generate"))
            elif act == "compare":
                arrange(tx, self.frontier(r))
            else:
                queue(tx, "overview", job["id"], reason=answer["reason"])
            record["scheduled"] = [j["id"] for j in tx.jobs("ready") if j["id"] not in earlier]
            tx.event("decision", **record)
        elif action == "overview":
            stage = job["data"].get("stage", "final")
            r["overviews"].append(dict(result=answer, job=job["id"], reason=job["data"]["reason"],
                                       stage=stage, size=len(r["ideas"])))
            if stage == "final":
                s["phase"] = "complete" if admitted(r)[0] else "insufficient"
            tx.event("overview", job=job["id"], status=s["phase"], stage=stage)
        else:
            raise ValueError("unknown action")

    def change(self, tx, update):
        """Take interventions at the next transaction boundary with no live worker."""
        s = tx.s
        require(isinstance(update, dict) and update and set(update) <= {
            "goal", "criterion", "sources", "note", "candidate", "idea", "resources", "requirements",
            *FORMAL}, "invalid update")
        require(not s.get("change"), "previous intervention still draining")
        require(not tx.jobs("unknown", "failed"), "resolve failed tasks before intervention")
        study = dict(s.get("research", {}).get("study", s["config"]["study"]))
        for key in ("goal", "criterion", "note", "idea"):
            if key in update:
                require(isinstance(update[key], str) and update[key].strip(), f"invalid {key}")
                if key in ("goal", "criterion"):
                    study[key] = update[key]
        if "note" in update:
            study["scientist"] = [*study.get("scientist", []), update["note"]]
        if "sources" in update:
            check_mapping(update["sources"], "sources")
            require(update["sources"] and not set(study.get("sources", {})).intersection(update["sources"]),
                    "add new evidence under a fresh identifier")
            study["sources"] = {**study.get("sources", {}), **update["sources"]}
        if "resources" in update:
            check_mapping(update["resources"], "resources")
            study["resources"] = {**study.get("resources", {}), **update["resources"]}
        if "requirements" in update:
            validate_requirements(update)
            study["requirements"] = update["requirements"]
        if FORMAL.keys() & update.keys():
            require("research" in s, "research has not started")
            check_scientist(s["research"], study, update)
        if "candidate" in update:
            check_answer(make_packet("generate", dict(study=study)), update["candidate"])
        require(study != s.get("research", {}).get("study", s["config"]["study"])
                or "candidate" in update or "idea" in update or FORMAL.keys() & update.keys(),
                "intervention changes nothing")
        if s.get("research", {}).get("holds"):
            require(study != s["research"]["study"], "address the review hold with revised guidance")
        s["change"] = dict(study=study, update=update,
                           addressed=[h["job"] for h in s.get("research", {}).get("holds", [])])
        tx.event("scientist", update=update, active=tx.usage()["active"])
        self.advance(tx)

    def advance(self, tx):
        s = tx.s
        if s.get("change"):
            if tx.jobs("running", "unknown", "failed"):
                return
            pending = s.pop("change")
            update, study = pending["update"], pending["study"]
            previous = s.get("research")
            # An instruction received before a worker raised a risk cannot resolve that risk.
            new_holds = [h for h in (previous or {}).get("holds", [])
                         if h["job"] not in pending.get("addressed", [])]
            if previous:
                study = with_settled_sources(study, previous["study"])
            if previous and (study != previous["study"] or FORMAL.keys() & update.keys()):
                s.setdefault("history", []).append(dict(revision=s["revision"], research=previous))
                tx.db.execute("UPDATE jobs SET status='superseded' WHERE status='ready'")
                s["revision"] += 1
                r = s["research"] = new_research(study, previous)
                apply_scientist(r, update, s["revision"])
                if study == previous["study"] and previous["routes_open"]:
                    r.update(plan=previous["plan"], requirements=previous["requirements"])
                    launch_routes(tx, initial=False)
                else:
                    queue(tx, "plan", "start")
            elif not previous:
                s["research"] = new_research(study)
                queue(tx, "plan", "start")
            else:
                tx.db.execute("UPDATE jobs SET status='superseded' WHERE status='ready' "
                              "AND action IN ('decide', 'overview')")
            s["phase"] = "running"
            n = s["interventions"] = s.get("interventions", 0) + 1
            if "idea" in update:
                s["research"]["suggestions"][str(n)] = update["idea"]
            if "candidate" in update:
                propose(tx, update["candidate"], [], "scientist")
            if "idea" in update:
                if s["research"]["routes_open"]:
                    schedule_proposal(tx, f"scientist/{n}", route=update["idea"])
                else:
                    s["research"]["pending_ideas"].append(str(n))
            tx.event("applied", number=n, revision=s["revision"], study_hash=digest(study))
            if new_holds:
                s["research"]["holds"] = new_holds
                s["phase"] = "needs_review"
                tx.event("awaiting_guidance", revision=s["revision"], holds=new_holds)
                return
        super().advance(tx)
        if s["phase"] != "running" or s["paused"] or tx.jobs("ready", "failed", "unknown"):
            return
        active = tx.jobs("running")
        if not active or len(active) >= s["workers"]:
            return
        r = s["research"]
        outstanding = [j["id"] for j in active if j["action"] in {"generate", "evolve"}]
        if (not r["reviews"] or not outstanding or any(j["action"] == "decide" for j in active)
                or not any(j not in r.get("consulted", []) and tx.review_arrived_during(j)
                           for j in outstanding)):
            return
        # Pay for the consultation, a distinct route, and the original match if eligible.
        if reservations(tx)["free"] >= 1 + proposal_cost(r) + 4:
            r["consulted"] = sorted(set(r.get("consulted", [])) | set(outstanding))
            queue(tx, "decide", f"parallel/{s['issued']}", concurrent=outstanding)


class Single:
    """One serial author, its own last full answer and an accumulating research notebook."""
    skills = {}

    def advance(self, tx):
        s = tx.s
        notes = s.setdefault("baseline", [])
        if not tx.jobs("ready", "running", "failed", "unknown"):
            queue(tx, "single", len(notes) + 1)

    def select(self, tx, ready, active):
        require(len(ready) == 1 and not active, "the single author works sequentially")
        return ready[0], dict(mode="single", remaining=tx.s["limit"] - tx.s["issued"])

    def packet(self, tx, job):
        s = tx.s
        notes = s["baseline"]
        return make_packet("single", dict(study=s["config"]["study"], round=len(notes) + 1,
                                          previous=notes[-1] if notes else None,
                                          earlier_notes=[n["notebook"] for n in notes[:-1]],
                                          alternatives=[{k: n[k] for k in ("claim", "mechanism", "forecasts",
                                                                            "falsifier", "limitations")}
                                                        for n in notes[:-1]],
                                          remaining_after_this_call=s["limit"] - s["issued"] - 1))

    def accept(self, tx, job, packet, answer):
        check_answer(packet, answer)
        tx.s["baseline"].append(answer)
        self.advance(tx)

    def sample(self, tx):
        notes = tx.s.get("baseline", [])
        return dict(answer=notes[-1] if notes else None, rounds=len(notes))
