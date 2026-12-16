"""Descriptive statistics. Do not treat internal rankings as external validation."""
from collections import Counter, defaultdict

from attribution import contributions
from evidence import blocked, source_coverage
from methods import GENERATION, EVOLUTION
from tournament import admitted, contenders, latest_games


def trajectory(r, table):
    ids, aliases = admitted(r)
    credits = contributions(r)
    new = [k for k in ids if credits[k]["kind"] == "new_mechanism"]
    return dict(candidates=len(r["ideas"]), admitted=len(ids), duplicates=len(aliases),
                candidate_mechanisms=len(new), games=table["coverage"]["scored_pairs"],
                leaders=contenders(table), evidence_gaps=len(blocked(r)),
                reviews=sum(map(len, r["reviews"].values())))


def track(r, job, table):
    point = trajectory(r, table)
    points = r.setdefault("trajectory", [])
    if not points or points[-1]["values"] != point:
        points.append(dict(job=job, values=point))


def parent_results(r, table):
    active = {m["id"]: m for m in table["matches"] if m["status"] in ("draw", "win")}
    links = [(key, parent) for key, item in r["ideas"].items() for parent in item["parents"]]
    matches = {frozenset(m["pair"]): m for m in active.values()}
    results = []
    for child, parent in links:
        game = matches.get(frozenset((child, parent)))
        outcome = "untested" if not game else "draw" if not game["winner"] else (
            "win" if game["winner"] == child else "loss")
        results.append(dict(child=child, parent=parent, outcome=outcome,
                            match=game["id"] if game else None))
    counts = Counter(row["outcome"] for row in results)
    return dict(links=len(links), tested=len(links) - counts["untested"], wins=counts["win"],
                losses=counts["loss"], draws=counts["draw"], details=results, external=None)


def leader_history(r, table, parents, credits):
    """Use decisions, not intermediate queue events, as observations of a continuing lead."""
    decisions = [d for d in r["decisions"] if not d.get("concurrent") and not d.get("superseded")]
    history = {}
    for index, group in enumerate(table["groups"], 1):
        for row in group:
            if row["elo"] != group[0]["elo"]:
                break
            key = row["id"]
            previous = 0
            for decision in reversed(decisions):
                if key not in decision.get("leaders", []):
                    break
                previous += 1
            links = [item for item in parents["details"] if item["parent"] == key]
            failed = [item["child"] for item in links if item["outcome"] == "loss"
                      or credits[item["child"]]["kind"] == "wording"]
            check = r["reviews"][key][-1]
            history[key] = dict(group=index, elo=row["elo"], previous_decisions=previous,
                                wins=[m["id"] for m in table["matches"] if m["winner"] == key],
                                review=check["job"], issue=check["result"].get("issue", "unknown"),
                                children=[item["child"] for item in links], failed_children=failed,
                                stalled=len(failed) >= 2 and len(failed) == len(links))
    return history


def research_stats(r, table):
    ids, aliases = admitted(r)
    credits = contributions(r)
    methods, issues, reviewers = {}, {}, {}
    affected = defaultdict(set)
    for key, item in r["ideas"].items():
        for method in item["proposal"].get("work", {}):
            data = methods.setdefault(method, dict(attempts=0, reviewed=0, admitted=0, distinct=0,
                                                   new_mechanisms=0, repeated=0))
            data["attempts"] += 1
            data["reviewed"] += int(bool(r["reviews"].get(key)))
            data["admitted"] += int(key in ids)
            kind = credits[key]["kind"]
            data["distinct"] += int(key in ids and kind not in {"wording", "uncertain"})
            data["new_mechanisms"] += int(key in ids and kind == "new_mechanism")
            data["repeated"] += int(key in aliases or kind in {"wording", "elaboration", "parameter"})
    for data in methods.values():
        data["new_fraction"] = (round(data["new_mechanisms"] / data["reviewed"], 3)
                                if data["reviewed"] else None)
    for key, rows in r["reviews"].items():
        for row in rows:
            result = row["result"]
            issue, severity = result.get("issue", "unknown"), result.get("severity")
            method = row.get("method", "unspecified")
            check = reviewers.setdefault(method, dict(reviews=0, critical=0, major=0))
            check["reviews"] += 1
            if severity in ("critical", "major"):
                check[severity] += 1
            if issue == "none":
                continue
            data = issues.setdefault(issue, dict(reviews=0, critical=0, major=0, after_feedback=0))
            data["reviews"] += 1
            affected[issue].add(key)
            data["candidates"] = len(affected[issue])
            data["after_feedback"] += int(bool(row.get("feedback")))
            if severity in ("critical", "major"):
                data[severity] += 1
    clusters = [sorted(set(family) & set(ids)) for family in r.get("families", [])]
    clusters = [group for group in clusters if group]
    members = {key for group in clusters for key in group}
    clusters.extend([key] for key in ids if key not in members)
    largest = max(map(len, clusters), default=0)
    latest = trajectory(r, table)
    points = r.get("trajectory", [])
    values = [point["values"] for point in points]
    trend = dict(latest=latest, earlier=values[-5:-1], observations=len(values))
    for field in ("candidate_mechanisms", "admitted", "games", "leaders"):
        stable = 0
        for item in reversed(values[:-1]):
            if item[field] != latest[field]:
                break
            stable += 1
        trend["unchanged_" + field] = stable
    parents = parent_results(r, table)
    return dict(methods=methods, contributions=credits, issues=issues, review_methods=reviewers,
                source_coverage=source_coverage(r["study"]),
                families=dict(members=clusters, count=len(clusters), admitted=len(ids),
                              largest_share=round(largest / len(ids), 3) if ids else None),
                untried=dict(generate=sorted(set(GENERATION) - methods.keys()),
                             evolve=sorted(set(EVOLUTION) - methods.keys())),
                parent_comparisons=parents, leader_history=leader_history(r, table, parents, credits), trend=trend,
                unresolved=[m["id"] for m in latest_games(r).values()
                            if m.get("outcome", {}).get("status") in {"abstain", "disputed"}])
