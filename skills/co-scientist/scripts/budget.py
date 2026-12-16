"""Cost of finishing already authorized work, in outer worker calls."""
from evidence import necessary
from methods import REVIEWS


def assessment_cost(r, key, action):
    """Minimum calls through an affirmative assessment, including mandatory successors."""
    done = {row["method"] for row in r["reviews"].get(key, [])}
    done.add(action)
    if "integrate" in done:
        done.add("decompose")
    # One question and a synthesis are the minimum after decomposition.
    cost = 3 if action == "decompose" else 1
    return cost + sum(3 if method == "decompose" else 1 for method in necessary(r) if method not in done)


def review_cost(r):
    return 1 + sum(3 if action == "decompose" else 1 for action in necessary(r))


def proposal_cost(r):
    # Generation, assessment and a batched comparison against all earlier ideas.
    return 2 + review_cost(r)


def provisional_cost(r):
    """Start at least one review in launch order. Other routes may be deferred."""
    for index, key in enumerate(sorted(r["ideas"])):
        if key not in r["withdrawn"]:
            return review_cost(r) + int(index > 0)
    return proposal_cost(r) - int(not r["ideas"])


def match_cost(pair):
    return 4 if pair["debate"] else 2


def reservations(tx):
    """Ready jobs still need paying. Running jobs only reserve their unissued successors."""
    r = tx.s["research"]
    work = tx.jobs("ready", "running")
    waiting = sum(job["status"] == "ready" for job in work)
    successors, proposals, batches = 0, 0, set()
    for job in work:
        action, data = job["action"], job["data"]
        if action in ("generate", "evolve"):
            proposals += 1
            successors += proposal_cost(r) - 1
        elif action in ("opening", "reply"):
            successors += 3 if action == "opening" else 2
        elif action == "verify":
            batches.add(data["batch"])
        elif action in (*REVIEWS, "decompose"):
            successors += assessment_cost(r, data["target"], action) - 1
            if action == "decompose" and job["status"] == "running":
                successors += tx.running_capacity(job["id"]) - 1
    if proposals and not r["ideas"]:
        successors -= 1  # The first proposal has no earlier neighbor.
    for batch in batches:
        target = r["investigations"][batch]["target"]
        successors += assessment_cost(r, target, "integrate")
    synthesis = int(not any(j["action"] == "overview" and j["data"].get("stage") != "intermediate"
                            for j in work))
    return dict(ready=waiting, successors=successors, synthesis=synthesis,
                free=tx.s["limit"] - tx.s["issued"] - waiting - successors - synthesis)


def premise_capacity(tx):
    """Split uncommitted checks across routes still awaiting their first question budget."""
    research = tx.s["research"]
    required = "decompose" in necessary(research)
    lanes = 0
    for job in tx.jobs("ready", "running"):
        action, data = job["action"], job["data"]
        if action == "decompose":
            # A running decomposition has already reserved its share.
            lanes += int(job["status"] == "ready")
        elif required and action in ("generate", "evolve"):
            lanes += 1
        elif required and action in REVIEWS and action != "integrate":
            history = research["reviews"].get(data["target"], [])
            lanes += int(not any(v["method"] == "integrate" for v in history))
    spare = max(0, reservations(tx)["free"])
    # Each route's first verification and synthesis are already in reservations.
    return 1 + (spare + lanes - 1) // lanes


def defer(tx, action, subject, cost, **data):
    r = tx.s["research"]
    ticket = dict(action=action, subject=subject, cost=cost, data=data)
    if not any(i["action"] == action and i["subject"] == subject for i in r["deferred"]):
        r["deferred"].append(ticket)
        tx.event("deferred", revision=tx.s["revision"], **ticket)
