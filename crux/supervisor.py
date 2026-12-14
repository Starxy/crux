"""Supervise continuous work. LLM proposals are constrained by the admissible frontier."""

from collections import Counter

from . import meta, tournament
from .proximity import representatives
from .providers import schema
from .review.contracts import digest, require


def statistics(ctx):
    s, limits = ctx.s, ctx.limits
    pool = list(s["ideas"].values())
    active = [h for h in pool if h["status"] == "active"]
    coverage = sum(max(0, limits["min_games"] - h["games"]) for h in active)
    unreviewed = sum(h["status"] in {"screening", "reviewing"} for h in pool)
    edges_due = len(pool)*(len(pool)-1)//2 - len(s["edges"])
    successes = [m for m in s["matches"] if m["status"] == "scored"]
    epoch = [m for m in successes if m["epoch"] == s["epoch"]]
    attempted = [m for m in s["matches"] if m["epoch"] == s["epoch"]]
    latest = s["feedback"][-1] if s["feedback"] else None
    since_meta = len(s["matches"]) - (latest["at_match"] if latest else 0)
    ranking = tournament.leaders(s["ideas"])
    traces = [m.get("leader") for m in successes[-3:]]
    stable = len(traces) >= 2 and traces[-1] and traces[-1] == traces[-2]
    methods = {}
    for h in pool:
        m = methods.setdefault(h["method"], {"created":0, "admitted":0, "games":0, "wins":0})
        m["created"] += 1
        m["admitted"] += int(h["elo"] is not None)
        m["games"] += h["games"]
        m["wins"] += h["wins"]
    for method in methods.values():
        method["admission_rate"] = round(method["admitted"]/method["created"], 4)
        method["win_rate"] = round(method["wins"]/method["games"], 4) if method["games"] else None
    # Pressure is recomputed on every dispatch, including after a concurrent completion.
    weights = {
        "supervisor": 6,
        "generation": 1 + 4/(1+len(active)),
        "reflection": 2 + min(6, unreviewed),
        "proximity": 1 + min(5, edges_due),
        "ranking": 2 + min(6, coverage) + int(bool(active)),
        "evolution": 1 + 4*int(bool(stable)),
        "meta": 1 + min(6, 4*since_meta/limits["meta_every"]),
    }
    weights = {k:round(v*ctx.cfg["weights"].get(k, 1), 3) for k,v in weights.items()}
    return {"epoch":s["epoch"], "ideas":len(pool), "active":len(active), "leaders":ranking[:10],
            "review_due":unreviewed, "coverage_due":coverage, "edges_due":edges_due,
            "matches":len(s["matches"]), "valid":len(successes), "invalid":len(s["matches"])-len(successes),
            "since_meta":since_meta, "epoch_matches":len(epoch), "stable":bool(stable),
            "attempted_this_epoch":len(attempted),
            "debated":any(m["mode"] == "ranking_debate" for m in attempted),
            "debate_scored":any(m["mode"] == "ranking_debate" for m in epoch),
            "by_method":methods, "used":dict(s["used"]), "weights":weights,
            "remaining":{"calls":limits["max_calls"]-s["used"]["calls"],
                         "tokens":limits["max_tokens"]-s["used"]["tokens"]-s["used"]["held"],
                         "matches":limits["max_matches"]-len(s["matches"]),
                         "seconds":round(max(0, ctx.db.seconds_left()),2)}}


def sample(jobs, weights, active, draw):
    """One weight per available role, then FIFO within the sampled role."""
    loads = Counter(task.role for task in active)
    available = sorted({job.role for job in jobs})
    effective = {r:weights[r]/(1+loads[r]) for r in available}
    cursor = draw * sum(effective.values())
    for role, weight in effective.items():
        cursor -= weight
        if cursor < 0:
            break
    def priority(job):
        return job.kind not in {"admit", "plan"}, job.role != role, job.ordinal
    return sorted(jobs, key=priority), effective


def prioritize(ctx, jobs, active):
    stats = statistics(ctx)
    seed = [ctx.cfg["seed"], stats["used"]["calls"], stats["used"]["searches"],
            [j.key for j in jobs], sorted(j.key for j in active)]
    draw = int(digest(seed)[:13],16)/2**52
    return sample(jobs, stats["weights"], active, draw)


def request(ctx, job):
    d = job.data
    return ctx.call(job, "Allocate the next growth slot, using review backlog, past method yield, "
                    "unresolved objections, stability, remaining budget and scientific value. Select "
                    "an allowed action and method. Give specific guidance for the next worker. "
                    "The supervisor enforces hard limits and tournament coverage.",
                    schema(action=tuple(d["actions"]), method=tuple(d["methods"]), reason=str, focus=str),
                    context=d, output=600)


def apply(ctx, job, answer):
    s, d = ctx.s, job.data
    action, method = answer["action"], answer["method"]
    require(action in d["actions"] and method in d["methods"], "action outside frontier")
    s["epoch"] += 1
    s["decisions"].append({**answer, "allowed":d["actions"], "epoch":s["epoch"],
                           "at_match":len(s["matches"]), "basis":d["statistics"]})
    if action == "evolve":
        top = tournament.leaders(s["ideas"], 5)
        require(top, "evolution needs a ranked candidate")
        if method == "combine":
            parents = top[:2]
        elif method == "simplify":
            parents = [top[min(len(top)-1, 2)]]
        elif method in {"inspiration", "out_of_box"}:
            diverse = representatives(s, top)
            parents = diverse[:2] if method == "inspiration" else diverse
        else:
            parents = top[:1]
        ctx.issue(method, parents=parents)
    elif action == "expand":
        ctx.issue("expand")
    else:
        methods = ctx.cfg["initial_methods"]
        ctx.issue(min(methods, key=lambda m: d["statistics"]["by_method"].get(m, {}).get("created",0)))


def strategy(ctx, stats):
    """Favour a first real child and a first expansion before repeated exploitation."""
    s = ctx.s
    top = stats["leaders"][:5]
    counts = Counter(h["origin"] for h in s["ideas"].values())
    methods = [k for k in ctx.cfg["evolution"] if k != "combine" or len(top) > 1]
    if not top or not methods:
        actions = ["generate"]
        methods = ["seed"]
    elif not counts["evolution"]:
        actions = ["evolve"]
    elif "expand" not in stats["by_method"] and s["overviews"]:
        actions = ["expand"]
        methods = ["expand"]
    else:
        actions = (["evolve","expand","generate"] if stats["stable"] else
                   ["expand","generate","evolve"])
        # Spend scarce slots on previously untried operators first.
        methods = [m for m in methods if m not in stats["by_method"]] or methods
    ctx.enqueue("supervisor", "strategy", s["epoch"]+1, actions=actions, methods=methods,
                statistics=stats, top=[s["ideas"][h]["body"]["title"] for h in top],
                limits=ctx.limits)


def pair(ctx):
    s, l = ctx.s, ctx.limits
    return tournament.choose_pair(s["ideas"], s["matches"], s["edges"], top=l["top_group"],
                                  floor=l["min_games"], cap=l["max_matches_per_idea"],
                                  epoch=s["epoch"], seed=ctx.cfg["seed"],
                                  semantic=ctx.cfg["semantic_neighbors"])


def match_cost(ctx, match):
    if match["mode"] == "pairwise":
        return 1
    return ctx.limits["debate_turns"] * (2 if ctx.cfg["swap_top"] else 1)


def can_play(ctx, stats):
    return (stats["matches"] < ctx.limits["max_matches"]
            and stats["invalid"] < ctx.limits["max_invalid_matches"])


def refill(ctx):
    """Called after result commits and idle periods. At most one comparison owns Elo at a time."""
    s, limits = ctx.s, ctx.limits
    stats = statistics(ctx)
    pending = ctx.db.pending(running=True)
    if pending:
        previous = s["statistics"][-1]["used"]["calls"] if s["statistics"] else 0
        if stats["used"]["calls"] - previous >= max(8,2*limits["workers"]):
            s["statistics"].append(stats)
            ctx.db.event("policy", statistics=stats)
        # When ratings and both reviews are ready, one coverage match can overlap
        # unrelated still-running work. Never race a revision or a policy decision.
        if (stats["active"] >= 2 and stats["coverage_due"] and can_play(ctx, stats)
                and not stats["edges_due"] and
                not any(j.role in {"meta","ranking","supervisor"} or j.kind == "recurrent" for j in pending)):
            match = pair(ctx)
            if (match and match["missing"] and
                    (not stats["valid"] or stats["used"]["calls"] + match_cost(ctx,match) + 1
                     <= limits["max_calls"])):
                tournament.start(ctx, match)
        return
    s["statistics"].append(stats)
    ctx.db.event("policy", statistics=stats)
    match = pair(ctx) if can_play(ctx, stats) else None
    scored = stats["valid"]
    room = len(s["slots"]) < limits["max_ideas"] and s["epoch"] < limits["max_epochs"]
    if not scored and not match:
        if room and can_play(ctx, stats):
            strategy(ctx, stats)
        else:
            s.update(phase="insufficient", stop="no_valid_comparison")
        return
    calls_left = limits["max_calls"] - stats["used"]["calls"]
    reserve = bool(scored and match and calls_left < match_cost(ctx,match)+1)
    if reserve:
        ctx.db.event("reserve_for_overview", remaining=calls_left, next_match=match_cost(ctx,match))
        match = None
    # An inconclusive debate used its full budget even though neither Elo changed.
    # Protect the last available coverage games before repeating a panel.
    remaining = limits["max_matches"] - stats["matches"]
    open_games = sum(max(0, limits["max_matches_per_idea"]-h["games"])
                     for h in s["ideas"].values() if h["status"] == "active")
    target = limits["min_games"]
    # Conservative cost of one reviewed entrant, its new edges and one overview.
    growth_calls = (8 + (len(s["ideas"])+5)//6 + limits["max_assumptions"] +
                    min(len(s["sources"]),limits["max_observations"]) + target)
    room = room and calls_left >= growth_calls and remaining >= target and (
        open_games >= target or (len(s["slots"])+2 <= limits["max_ideas"]
                                 and s["epoch"]+2 <= limits["max_epochs"]))
    last_opportunity = room and remaining == target and not stats["coverage_due"]
    need_depth = (match and match["mode"] == "ranking_debate"
                  and not stats["debated"] and not last_opportunity)
    # Give new entrants a shot even when no incumbent can improve any further.
    if match and (match["missing"] or not scored):
        tournament.start(ctx, match)
        return
    last = s["feedback"][-1] if s["feedback"] else None
    since = stats["used"]["seconds"] - (last.get("active_seconds",0) if last else 0)
    due = (stats["since_meta"] >= limits["meta_every"] or
           (stats["since_meta"] and since >= limits["meta_seconds"]))
    improve = room and stats["leaders"] and not need_depth and (
        stats["stable"] or stats["attempted_this_epoch"] >= 2 or last_opportunity or not match)
    if (calls_left >= 3 and (due or improve or not match)
            and (not last or stats["since_meta"] or s.get("feedback_pending"))):
        meta.schedule_feedback(ctx)
        return
    if improve and can_play(ctx, stats):
        if not s["overviews"] or (len(s["feedback"]) % limits["overview_every"] == 0 and
                                  s["overviews"][-1]["at_match"] != stats["matches"]):
            meta.schedule_overview(ctx, final=False)
        else:
            strategy(ctx, stats)
        return
    if match:
        if (calls_left > match_cost(ctx,match)+1 and
                last and len(s["feedback"]) % limits["overview_every"] == 0
                and stats["since_meta"] == 0
                and (not s["overviews"] or s["overviews"][-1]["at_match"] != stats["matches"])):
            meta.schedule_overview(ctx, final=False)
        else:
            tournament.start(ctx, match)
        return
    if not stats["leaders"]:
        s.update(phase="insufficient", stop="no_active_leader")
        return
    reason = ("reserved_for_overview" if reserve else
              "max_matches" if stats["matches"] >= limits["max_matches"]
              else "invalid_limit" if stats["invalid"] >= limits["max_invalid_matches"]
              else "no_eligible_pairs")
    s["shortfall"] = {h["id"]:target-h["games"] for h in s["ideas"].values()
                      if h["status"] == "active" and h["games"] < target}
    meta.schedule_overview(ctx, final=True, reason=reason)
