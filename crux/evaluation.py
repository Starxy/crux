"""Offline, packet-bound votes. Keep automated preference and human judgement separate."""
from collections import Counter

from .config import no_secrets
from .review.contracts import digest, fields, identifier, read, require, string, write


def template(packet):
    return {"packet_hash":digest(packet), "reviewer":"", "kind":"",
            "answers":[{"id":q["id"], "choice":"", "reason":""} for q in packet["questions"]]}


def check_ballot(ballot, packet):
    no_secrets(ballot)
    fields(ballot, "packet_hash reviewer kind answers", "ballot")
    require(ballot["packet_hash"] == digest(packet), "wrong blind packet")
    reviewer = identifier(ballot["reviewer"])
    require(ballot["kind"] in ("human","automated"), "unknown reviewer kind")
    expected = {q["id"] for q in packet["questions"]}
    answers = ballot["answers"]
    require(isinstance(answers,list) and expected and len(answers) == len(expected),
            "complete each item or explicitly abstain")
    for answer in answers:
        fields(answer, "id choice reason", "answer")
        item = identifier(answer["id"])
        require(item in expected and answer["choice"] in packet["choices"], "unknown item or vote")
        expected.remove(item)
        require(len(string(answer["reason"], "reason")) <= 3000, "reason too long")
    return reviewer


def collect(root, packet, mapping, submissions=()):
    folder = root/"assessments"
    registered, incoming = {}, {}
    for path in sorted(folder.glob("*.json")):
        vote = read(path)
        name = check_ballot(vote, packet)
        require(path.stem == digest(name) and name not in registered, "duplicate or renamed ballot")
        registered[name] = vote
    for path in submissions:
        vote = read(path)
        name = check_ballot(vote, packet)
        if name in registered:
            require(vote == registered[name], "reviewer has already submitted a different ballot")
        else:
            incoming[name] = registered[name] = vote
    if incoming:
        folder.mkdir(exist_ok=True)
        for name, vote in incoming.items():
            write(folder/(digest(name)+".json"), vote)
    counts, reviewers = {}, Counter()
    for vote in registered.values():
        kind = vote["kind"]
        reviewers[kind] += 1
        for answer in vote["answers"]:
            item = mapping[answer["id"]]
            choice = answer["choice"]
            if item["kind"] == "matched":
                group = f"matched_{item['A']['budget']}"
                outcome = item[choice]["arm"] if choice in ("A","B") else choice
            else:
                lo, hi = sorted(item[x]["budget"] for x in ("A","B"))
                group = f"scaling_{item['A']['arm']}_{lo}_{hi}"
                outcome = choice
                if choice in ("A","B"):
                    outcome = "higher" if item[choice]["budget"] == hi else "lower"
            counts.setdefault(kind, {}).setdefault(group, Counter())[outcome] += 1
    return {"packet_hash":digest(packet), "reviewers":dict(reviewers), "counts":counts,
            "ballots":sorted(map(digest, registered.values()))}
