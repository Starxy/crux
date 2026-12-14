"""Check a research snapshot, prepare a blind pair, or replay its recorded matches."""

import argparse
from collections import Counter, defaultdict
from pathlib import Path
from uuid import uuid4

from .contracts import (CANDIDATE, digest, fields, identifier, index,
                       read, require, rows, run, string, texts, unique, validate_task, write)


def refs(values, allowed, label, *, optional=False):
    names = texts(values, label, allow_empty=optional)
    require(all(name in allowed for name in names), f"unknown reference in {label}")
    return set(names)


def check_sources(study):
    materials = index(study["materials"], "source version access locator text", "material",
                      allow_empty=True)
    for m in materials.values():
        for key in ("source", "version", "locator", "text"):
            string(m[key], key)
        require(m["access"] in ("full_text", "provided", "abstract", "metadata"),
                "unknown access level")
    evidence = index(study["evidence"], "material excerpt claim relation context", "evidence",
                     allow_empty=True)
    for eid, e in evidence.items():
        m = materials.get(identifier(e["material"]))
        require(m and string(e["excerpt"], eid) in m["text"], f"{eid}: excerpt not found")
        string(e["claim"], eid)
        string(e["context"], eid)
        require(e["relation"] in ("supports", "contradicts", "background", "unknown"),
                f"{eid}: bad relation")
        if m["access"] in ("metadata", "abstract"):
            require(e["relation"] in ("background", "unknown"),
                    f"{eid}: no direct evidence from an index or abstract")
    return evidence


def check_reviews(study, proposals, evidence):
    reviews = index(study["reviews"], "proposal reviewer kind decision novelty reason addresses",
                    "review", allow_empty=True)
    by_proposal = defaultdict(list)
    for rid, review in reviews.items():
        pid = identifier(review["proposal"])
        require(pid in proposals, f"{rid}: unknown proposal")
        identifier(review["reviewer"])
        string(review["reason"], rid)
        kind = review["kind"]
        require(kind in ("screen", "evidence", "method", "recheck"), f"{rid}: bad kind")
        require(review["decision"] in ("pass", "blocked", "revise", "reject"),
                f"{rid}: bad decision")
        if kind == "evidence":
            require(review["novelty"] in ("difference", "covered", "unknown"), f"{rid}: bad novelty")
        else:
            require(review["novelty"] is None, f"{rid}: novelty belongs to evidence review")
        addressed = refs(review["addresses"], reviews, rid, optional=True)
        require(bool(addressed) == (kind == "recheck"), f"{rid}: recheck must name objections")
        by_proposal[pid].append(review)

    eligible = set()
    seen = set()
    for pid, p in proposals.items():
        identifier(p["author"])
        for key in CANDIDATE.split():
            string(p[key], f"{pid}.{key}")
        refs(p["evidence"], evidence, pid, optional=True)
        parents = refs(p["parents"], seen, f"{pid}.parents", optional=True)
        seen.add(pid)
        changes = set()
        for change in rows(p["changes"], pid, allow_empty=True):
            fields(change, "review response", pid)
            string(change["response"], pid)
            rid = identifier(change["review"])
            require(rid in reviews and reviews[rid]["proposal"] in parents and rid not in changes,
                    f"{pid}: change must cite a distinct review of a parent")
            changes.add(rid)
        require(bool(changes) == bool(parents), f"{pid}: missing parent or response")
        for parent in parents:
            require(any(reviews[r]["proposal"] == parent for r in changes),
                    f"{pid}: no response for parent {parent}")
            outstanding = {r["id"] for r in by_proposal[parent] if r["decision"] != "pass"}
            require(outstanding <= changes, f"{pid}: missing response to {sorted(outstanding - changes)}")
            require(any(p[k] != proposals[parent][k] for k in CANDIDATE.split())
                    or set(p["evidence"]) != set(proposals[parent]["evidence"]), f"{pid}: unchanged revision")

        reports = by_proposal[pid]
        covered = {r for report in reports for r in report["addresses"]}
        require(covered <= changes, f"{pid}: recheck does not match changes")
        if not {"screen", "evidence", "method"} <= {r["kind"] for r in reports}:
            continue
        if changes != covered or any(r["decision"] != "pass" for r in reports):
            continue
        if study["goal"]["require_novelty"]:
            if any(r["novelty"] != "difference" for r in reports if r["kind"] == "evidence"):
                continue
            if not any(evidence[e]["relation"] in ("supports", "contradicts") for e in p["evidence"]):
                continue
        eligible.add(pid)
    return reviews, eligible


def check_neighbors(study, proposals):
    pairs = set()
    for link in rows(study["neighbors"], "neighbors", allow_empty=True):
        fields(link, "pair relation reason test", "neighbor")
        pair = frozenset(refs(link["pair"], proposals, "neighbor pair"))
        require(len(pair) == 2 and pair not in pairs, "invalid or duplicate neighbor pair")
        for key in ("relation", "reason", "test"):
            string(link[key], key)
        pairs.add(pair)
    return pairs


def check_pair(pair, eligible, neighbors):
    require(len(pair) == 2 and set(pair) <= eligible, "pair needs two eligible versions")
    require(frozenset(pair) in neighbors, "record the proximity assessment before comparing")


def replay(study, proposals, eligible, neighbors):
    matches = index(study["matches"], "pair swap_required votes", "match", allow_empty=True)
    seen_pairs, sessions = set(), set()
    ratings = defaultdict(lambda: 1200.0)
    games = Counter()
    outcomes = {}
    for mid, match in matches.items():
        pair = texts(match["pair"], mid)
        check_pair(pair, eligible, neighbors)
        require(frozenset(pair) not in seen_pairs, f"{mid}: same comparison counted twice")
        seen_pairs.add(frozenset(pair))
        require(type(match["swap_required"]) is bool, f"{mid}: bad swap requirement")
        orders = ["AB", "BA"] if match["swap_required"] else ["AB"]
        results = []
        authors = {proposals[pid]["author"] for pid in pair}
        for vote in rows(match["votes"], mid, allow_empty=True):
            fields(vote, "session order choice reason", mid)
            session = identifier(vote["session"])
            require(session not in authors | sessions, f"{mid}: author or reused judging session")
            sessions.add(session)
            string(vote["reason"], mid)
            order, choice = vote["order"], vote["choice"]
            require(order in orders, f"{mid}: duplicate or unexpected ballot order")
            orders.remove(order)
            require(choice in ("A", "B", "tie", "abstain", "failed"), f"{mid}: invalid vote")
            # Convert from the shown aliases to left's actual outcome before comparing ballots.
            if choice in ("A", "B"):
                results.append(float(order.index(choice) == 0))
            else:
                results.append(0.5 if choice == "tie" else choice)
        if "failed" in results or "abstain" in results or orders:
            outcomes[mid] = "failed" if "failed" in results else (
                "abstain" if "abstain" in results else "pending")
        elif len(set(results)) != 1:
            outcomes[mid] = "disputed"
        else:
            left, right = pair
            expected = 1 / (1 + 10 ** ((ratings[right] - ratings[left]) / 400))
            delta = 24 * (results[0] - expected)
            ratings[left] += delta
            ratings[right] -= delta
            games.update(pair)
            outcomes[mid] = "tie" if results[0] == 0.5 else (left if results[0] else right)
    parents = {parent for p in proposals.values() for parent in p["parents"]}
    table = [{"id": pid, "elo": round(ratings[pid], 2), "games": games[pid],
              "has_revision": pid in parents}
             for pid in sorted(ratings, key=lambda pid: (-ratings[pid], pid))]
    return matches, {"matches": outcomes, "standings": table,
                     "unranked": sorted(proposals.keys() - ratings.keys())}


def inspect(study):
    fields(study, "goal materials evidence proposals reviews neighbors matches feedback", "study")
    goal = study["goal"]
    fields(goal, "question criteria require_novelty", "goal")
    string(goal["question"], "question")
    texts(goal["criteria"], "criteria")
    require(type(goal["require_novelty"]) is bool, "require_novelty must be boolean")
    evidence = check_sources(study)
    proposals = index(study["proposals"], "parents author evidence changes " + CANDIDATE,
                      "proposal", allow_empty=True)
    reviews, eligible = check_reviews(study, proposals, evidence)
    neighbors = check_neighbors(study, proposals)
    matches, table = replay(study, proposals, eligible, neighbors)
    feedback = index(study["feedback"], "sources action check", "feedback", allow_empty=True)
    unique([row["id"] for group in ("materials", "evidence", "proposals", "reviews", "matches",
                                    "feedback") for row in study[group]], "study id")
    for fid, item in feedback.items():
        refs(item["sources"], reviews.keys() | matches.keys(), fid)
        string(item["action"], fid)
        string(item["check"], fid)
    return proposals, eligible, neighbors, table


def blind_pair(study, proposals, pair, out):
    aliases = dict(zip("AB", pair))
    candidates = {a: {key: proposals[pid][key] for key in CANDIDATE.split()}
                  for a, pid in aliases.items()}
    selected = {e for pid in pair for e in proposals[pid]["evidence"]}
    evidence = {e["id"]: e for e in study["evidence"] if e["id"] in selected}
    # Only the selected excerpts travel. The identity and source map stay local.
    refs = {f"D{i}": key for i, key in enumerate(sorted(evidence), start=1)}
    materials = [{"id": alias, "locator": alias, "text": evidence[key]["excerpt"]}
                 for alias, key in refs.items()]
    task = {"task_id": "T" + uuid4().hex, "kind": "comparison",
            "input_version": "V" + digest([study["goal"], candidates, materials])[:24],
            "question": study["goal"]["question"], "criteria": study["goal"]["criteria"],
            "scope": "provided_material_only", "may_delegate": False,
            "candidates": candidates, "materials": materials}
    validate_task(task)
    private = {"task_id": task["task_id"], "input_version": task["input_version"],
               "aliases": aliases, "evidence": refs, "task_hash": digest(task),
               "study_hash": digest(study)}
    out.mkdir(parents=True, mode=0o700)
    write(out / "mapping.private.json", private)
    write(out / "task.json", task)
    return {"task": str(out / "task.json"), "notice": "Review free text. Keep the mapping private."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    for action in ("check", "standings", "pair"):
        cmd = commands.add_parser(action)
        cmd.add_argument("study", type=Path)
    cmd.add_argument("pair", nargs=2, metavar="VERSION")
    cmd.add_argument("--out", type=Path, required=True)
    cmd.add_argument("--swap", action="store_true")
    args = parser.parse_args()
    study = read(args.study)
    proposals, eligible, neighbors, table = inspect(study)
    if args.action == "check":
        return {"valid": True, "study_hash": digest(study), "eligible": sorted(eligible),
                "not_eligible": sorted(proposals.keys() - eligible)}
    if args.action == "standings":
        return table
    check_pair(args.pair, eligible, neighbors)
    pair = args.pair[::-1] if args.swap else args.pair
    return blind_pair(study, proposals, pair, args.out)


if __name__ == "__main__":
    run(main)
