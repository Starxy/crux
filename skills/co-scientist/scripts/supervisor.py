"""Research choices are model decisions. The coordinator checks prerequisites and accounts for work."""
from collections import Counter

from ledger import digest, require
from protocol import check_answer, make_packet
from research import Research, evolve, examine, new_research, propose, queue, synopsis
from tournament import admitted, arrange, contenders, pool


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
                              for m in r["matches"]), routes=routes)


def current_feedback(s):
    return s["feedback"][-1] if s["feedback"] and s["feedback"][-1]["revision"] == s["revision"] else None


def check_study(study):
    require(isinstance(study, dict) and set(study) <= {"goal", "criterion", "cases", "sources"},
            "study accepts goal, criterion, cases and sources")
    for k in ("goal", "criterion"):
        require(isinstance(study.get(k), str) and study[k].strip(), f"missing {k}")
    for k in ("cases", "sources"):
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
        weights = {"generation": 4 if stats["candidates"] < 2 else 1,
                   "reflection": 3 + backlog["reflection"], "proximity": 3 + len(stats["leaders"]),
                   "ranking": 4 + stats["unsettled"], "evolution": 2 + len(stats["leaders"]),
                   "meta-review": 2 + stats["unsettled"], "supervisor": 3}

        def priority(job):
            role = job["role"]
            return (weights[role] - busy[role] + (ready[-1]["id"] - job["id"]) / 4, -job["id"])

        job = max(ready, key=priority)
        return job, dict(backlog=backlog, active=busy, weights=weights, priority=priority(job)[0],
                         remaining=tx.s["limit"] - tx.s["issued"], progress=stats)

    def on_idle(self, tx):
        s = tx.s
        r = s["research"]
        stats = progress(r, self.table(r))
        last = current_feedback(s)
        if s["limit"] - s["issued"] == 1:
            queue(tx, "overview", s["issued"], reason="last call")
        elif (stats["reviews"] >= 2 and
                (not last or last["games"] < stats["games"] or last["reviews"] + 2 <= stats["reviews"])):
            queue(tx, "feedback", s["issued"])
        elif s["limit"] - s["issued"] == 2:
            queue(tx, "overview", s["issued"], reason="remaining calls")
        else:
            queue(tx, "decide", s["issued"])

    def choices(self, tx, remaining):
        r = tx.s["research"]
        table = self.table(r)
        # Reserve one call for synthesis. Only offer optional work that can reach a
        # review (and in the case of a match, both votes) before that reservation.
        options = {}
        if remaining >= 4:
            options["expand"] = "探查遗漏的机制或边界"
        ids, duplicates = admitted(r)
        leaders = contenders(table)
        last = current_feedback(tx.s)
        for key, rows in r["reviews"].items():
            row = rows[-1]
            if remaining >= 4 and key not in duplicates and row["result"]["verdict"] != "reject":
                reason = "依据竞争者的异议改进组内领先版本" if key in leaders else "修订关键缺陷"
                options[f"evolve/{key}"] = reason
                if remaining >= 7 and last and key in leaders and tx.s["workers"] > 1:
                    options[f"branch/{key}"] = "并行修订领先版本和探索反馈指出的不同方向"
            if remaining >= 2 and last and row["feedback"] < last["version"]:
                options[f"recheck/{key}"] = "以新共性检查复审既有版本"
        for m in r["matches"][-4:]:
            if remaining >= 4 and set(m["pair"]) <= set(ids):
                options["combine/" + "/".join(m["pair"])] = "结合双方各自解释的现象并加入拆分对照"
        pair = self.frontier(r)
        if pair and remaining >= (5 if pair["debate"] else 3):
            options["compare"] = "补充尚未覆盖的比较"
        options["finish"] = "依据充分或后续必须补充观测时，综合交付并说明限制"
        return options

    def supervisor_input(self, tx, job):
        s, action = tx.s, job["action"]
        r = s["research"]
        table = self.table(r)
        info = dict(plan=r["plan"], proposals=synopsis(r), progress=progress(r, table),
                    reviews={key: rows[-1]["result"] for key, rows in r["reviews"].items()},
                    matches=r["matches"][-4:], previous_decisions=r["decisions"][-3:])
        if action == "decide":
            remaining = s["limit"] - s["issued"] - 1
            info.update(choices=self.choices(tx, remaining), remaining_after_this_call=remaining,
                        continued=bool(s.get("continued")), next_pair=self.frontier(r),
                        families=self.graph(pool(r))["families"] if r["ideas"] else [])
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
            remaining = packet["inputs"]["remaining_after_this_call"]
            require(answer["choice"] in self.choices(tx, remaining), "decision no longer applicable")
            r["decisions"].append(dict(answer, job=job["id"], feedback=packet["feedback_version"]))
            tx.event("decision", job=job["id"], **answer)
            s["continued"] = False
            act, *keys = answer["choice"].split("/")
            if act == "expand":
                queue(tx, "generate", f"expand/{job['id']}", route=answer["focus"])
            elif act == "recheck":
                queue(tx, "recheck", job["id"], target=keys[0], focus=answer["focus"])
            elif act in ("evolve", "combine", "branch"):
                evolve(tx, keys, answer["focus"])
                if act == "branch":
                    queue(tx, "generate", f"branch/{job['id']}", route=current_feedback(s)["result"]["explore"])
            elif act == "compare":
                arrange(tx, self.frontier(r))
            else:
                queue(tx, "overview", job["id"], reason=answer["reason"])
        elif action == "overview":
            r["overviews"].append(dict(result=answer, job=job["id"], reason=job["data"]["reason"]))
            s["phase"] = "complete" if admitted(r)[0] else "insufficient"
            tx.event("overview", job=job["id"], status=s["phase"])
        else:
            raise ValueError("unknown action")

    def change(self, tx, update):
        """Take interventions at the next transaction boundary with no live worker."""
        s = tx.s
        require(isinstance(update, dict) and update and set(update) <= {
            "goal", "criterion", "sources", "note", "candidate", "idea"}, "invalid update")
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
        if "candidate" in update:
            check_answer(make_packet("generate", dict(study=study)), update["candidate"])
        require(study != s.get("research", {}).get("study", s["config"]["study"])
                or "candidate" in update or "idea" in update, "intervention changes nothing")
        s["change"] = dict(study=study, update=update)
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
            if previous and study != previous["study"]:
                s.setdefault("history", []).append(dict(revision=s["revision"], research=previous))
                tx.db.execute("UPDATE jobs SET status='superseded' WHERE status='ready'")
                s["revision"] += 1
                r = s["research"] = new_research(study)
                r["ideas"] = dict(previous["ideas"])
                for key in sorted(r["ideas"]):
                    examine(tx, key)
                queue(tx, "plan", "start")
            elif not previous:
                s["research"] = new_research(study)
                queue(tx, "plan", "start")
            else:
                tx.db.execute("UPDATE jobs SET status='superseded' WHERE status='ready' "
                              "AND action IN ('decide', 'overview')")
            s["phase"] = "running"
            n = s["interventions"] = s.get("interventions", 0) + 1
            if "candidate" in update:
                propose(tx, update["candidate"], [], "scientist")
            if "idea" in update:
                queue(tx, "generate", f"scientist/{n}", route=update["idea"])
            tx.event("applied", number=n, revision=s["revision"], study_hash=digest(study))
        super().advance(tx)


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
                                          remaining_after_this_call=s["limit"] - s["issued"] - 1))

    def accept(self, tx, job, packet, answer):
        check_answer(packet, answer)
        tx.s["baseline"].append(answer)
        self.advance(tx)

    def sample(self, tx):
        notes = tx.s.get("baseline", [])
        return dict(answer=notes[-1] if notes else None, rounds=len(notes))
