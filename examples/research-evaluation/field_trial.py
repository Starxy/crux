"""P5. Reconstruct paid observations and measure regret at each attainable budget."""
import hmac
from fractions import Fraction
from functools import lru_cache
from itertools import combinations, product
from math import isfinite
from statistics import fmean, mean, median, quantiles


VARIETIES = "甲乙丙"
ACTIONS = sorted((a for a in product(range(4), repeat=3) if sum(a) <= 4), key=lambda a: (sum(a), a))


def number(value):
    if type(value) not in (int, float) or not isfinite(value):
        raise ValueError("expected a finite number")
    return value


def menu():
    offers = {}
    for block in ("U", "W"):
        for v, name in enumerate(VARIETIES):
            for d in range(4):
                offers[f"S/{block}/{name}/{d}"] = 2, {(block, v, d)}
            for i, j in combinations(range(4), 2):
                offers[f"P/{block}/{name}/{i}/{j}"] = 3, {(block, v, i), (block, v, j)}
            offers[f"F/{block}/{name}"] = 5, {(block, v, d) for d in range(4)}
        for d in range(4):
            offers[f"X/{block}/{d}"] = 4, {(block, v, d) for v in range(3)}
    return offers


OFFERS = menu()


def matrix(rows):
    if len(rows) != 3 or any(len(row) != 4 for row in rows):
        raise ValueError("expected three varieties and four levels")
    return [[number(v) for v in row] for row in rows]


def regret(blocks):
    # Exact means keep one-unit improvements and tied random routes on their declared boundaries.
    tables = [[[Fraction(str(v)) for v in row] for row in b] for b in blocks]
    values = {a: mean(row[d] - row[0] for b in tables for row, d in zip(b, a)) for a in ACTIONS}
    best = max(values.values())
    return {a: best - score for a, score in values.items()}


def purchases(rows):
    if not rows or rows[0]["package"] != "START":
        raise ValueError("freeze an initial allocation at cost zero")
    used, cost, actions, packages = set(), 0, [], []
    for i, row in enumerate(rows):
        if i:
            package = row["package"]
            if package not in OFFERS:
                raise ValueError("unknown package")
            price, cells = OFFERS[package]
            if used & cells or cost + price > 15:
                raise ValueError("repeated cells or overspending")
            cost += price
            used.update(cells)
            packages.append(package)
        action = row["action"]
        if i and action is None:
            action = actions[-1][1]
        if (not isinstance(action, (list, tuple)) or not all(type(d) is int for d in action)
                or tuple(action) not in ACTIONS):
            raise ValueError("infeasible allocation")
        actions.append((cost, tuple(action)))
    return actions, packages


def trajectory(losses, actions):
    steps = {cost: losses[a] for cost, a in actions}
    curve = []
    for budget in range(16):
        if budget in steps:
            current = steps[budget]
        curve.append(current)
    return curve


def fixed_choice(data, cells):
    """Fit the prespecified ridge model. Exact arithmetic preserves the allocation tie break."""
    # Intercept, block (3), variety (3), dose (4), variety x dose (12).
    size = 23
    normal = [[Fraction(int(i == j and i > 0)) for j in range(size + 1)] for i in range(size)]
    for block, variety, dose in cells:
        indices = (0, 1 + ("B1", "U", "W").index(block), 4 + variety, 7 + dose, 11 + 4 * variety + dose)
        for i in indices:
            for j in indices:
                normal[i][j] += 1
            normal[i][-1] += Fraction(str(data[block][variety][dose]))
    # The unpenalized intercept has observations and every other column has penalty 1.
    for i, pivot in enumerate(normal):
        for row in normal[i + 1:]:
            if row[i]:
                weight = row[i] / pivot[i]
                for j in range(i, size + 1):
                    row[j] -= weight * pivot[j]
    coef = [0] * size
    for i in reversed(range(size)):
        row = normal[i]
        coef[i] = (row[-1] - sum(row[j] * coef[j] for j in range(i + 1, size))) / row[i]

    def value(action):
        # Terms common to all actions, including their zero-dose references, cancel.
        return sum(coef[7 + d] + coef[11 + 4*v + d] for v, d in enumerate(action))

    return max(ACTIONS, key=value)


def random_packages(types, seed, trial):
    """Uniform choice at each step among packages allowing the entire remaining sequence."""
    def possible(rest, seen):
        return not rest or any(possible(rest[1:], seen | cells) for key, (_, cells) in OFFERS.items()
                               if key[0] == rest[0] and not seen.intersection(cells))

    used, route = set(), []
    for index, kind in enumerate(types):
        allowed = [key for key, (_, cells) in OFFERS.items() if key[0] == kind and not used.intersection(cells)
                   and possible(types[index+1:], used | cells)]
        prefix = f"P5/sampling/{trial}/{index}/"
        package = min(allowed, key=lambda name: hmac.digest(seed, (prefix + name).encode(), "sha256"))
        used.update(OFFERS[package][1])
        route.append(package)
    return route


def reference_routes(truth, losses, packages, schedule, choose):
    def replay(route):
        seen = frozenset()
        actions = [schedule[0]]
        for key in route:
            price, cells = OFFERS[key]
            seen = seen | cells
            actions.append((actions[-1][0] + price, choose(seen)))
        return actions

    plans = dict(one_block=["F/U/甲", "F/U/乙", "F/U/丙"],
                 across_blocks=["X/U/0", "X/U/2", "X/W/2", "P/W/乙/1/3"])
    fixed = {k: mean(trajectory(losses, replay(route))) for k, route in plans.items()}
    if "route_seed" not in truth or not packages:
        return fixed, None
    seed = bytes.fromhex(truth["route_seed"])
    if len(seed) != 32:
        raise ValueError("expected a 256-bit sampling seed")
    kinds = "".join(p[0] for p in packages)
    actual = mean(trajectory(losses, schedule))
    draws = [replay(random_packages(kinds, seed, i)) for i in range(1000)]
    scores = [mean(trajectory(losses, route)) for route in draws]
    q1, mid, q3 = quantiles(scores, n=4, method="inclusive")
    by_block = {}
    for key, block in truth["V"].items():
        single = regret([block])
        by_block[key] = (median(mean(trajectory(single, route)) for route in draws)
                         - mean(trajectory(single, schedule)))
    return fixed, dict(count=len(scores), median=mid, quartiles=[q1, q3], gain_by_block=by_block,
                       win_fraction=fmean(.5 if s == actual else int(s > actual) for s in scores),
                       meaningful=mid - actual >= 1 and sum(v > 0 for v in by_block.values()) >= 2)


def acquisition(truth, losses, packages):
    """Hold the analyst fixed and evaluate only legal alternatives at the same price."""
    blocks = {"B1", "U", "W"}
    if not blocks.intersection(truth):
        return None
    if not blocks <= truth.keys():
        raise ValueError("incomplete development blocks")
    data = {b: matrix(truth[b]) for b in blocks}
    initial = {("B1", v, d) for v in range(3) for d in range(4)}

    @lru_cache(maxsize=8192)
    def choose(known):
        return fixed_choice(data, initial | known)

    known = frozenset()
    schedule = [(0, choose(known))]
    steps, above = [], []
    for package in packages:
        price, cells = OFFERS[package]
        cost, previous = schedule[-1]
        choices = {k: choose(known | q) for k, (p, q) in OFFERS.items()
                   if p == price and not known.intersection(q)}
        gains = {k: losses[previous] - losses[a] for k, a in choices.items()}
        gain = gains[package]
        mid = median(gains.values()) if len(gains) > 1 else None
        if mid is not None:
            above.append(gain > mid)
        steps.append(dict(package=package, alternatives=len(gains)-1, gain=gain, median=mid,
                          rank=1+sum(g > gain for g in gains.values()) if mid is not None else None,
                          missed=max(gains.values()) - gain if mid is not None else None))
        schedule.append((cost + price, choices[package]))
        known = known | cells
    plans, random = reference_routes(truth, losses, packages, schedule, choose)
    return dict(fixed_no_purchase=losses[schedule[0][1]], fixed_actual=mean(trajectory(losses, schedule)),
                plans=plans, random=random, steps=steps, opportunities=len(above),
                above_median_rate=fmean(above) if above else None)


def numeric_report(item):
    """Round only for JSON output, after the thresholds, ordering and ties have been evaluated."""
    if isinstance(item, dict):
        return {k: numeric_report(v) for k, v in item.items()}
    if isinstance(item, list):
        return [numeric_report(v) for v in item]
    return float(item) if isinstance(item, Fraction) else item


def field_score(truth, answer):
    held = {key: matrix(rows) for key, rows in truth["V"].items()}
    if len(held) != 3 or set(held) & {"B1", "U", "W"}:
        raise ValueError("need three separate validation blocks")
    actions, packages = purchases(answer)
    cost = actions[-1][0]
    losses = regret(held.values())
    curve = trajectory(losses, actions)
    gain = curve[0] - curve[-1]
    steps = []
    for row, (before, a), (after, b) in zip(answer[1:], actions, actions[1:]):
        delta = losses[a] - losses[b]
        steps.append(dict(package=row["package"], price=after - before, spent=after,
                          updated=row["action"] is not None, changed=a != b,
                          gain=delta, gain_per_point=delta / (after - before)))
    individual = {key: mean(trajectory(regret([b]), actions)) for key, b in held.items()}
    dropped = {key: mean(trajectory(regret([b for name, b in held.items() if name != key]), actions))
               for key in held}
    result = dict(loss=mean(curve), regret=curve, endpoint_gain=gain, endpoint_regret=curve[-1], spent=cost,
                  purchases=steps, limited_headroom=curve[0] < 1, decision_improved=gain >= 1,
                  gain_per_point=gain / cost if cost else None, individual=individual, leave_one_out=dropped,
                  feasible=len(ACTIONS), menu_size=len(OFFERS), acquisition=acquisition(truth, losses, packages))
    return numeric_report(result)
