"""Grade two frozen submissions to one question, after the evaluator releases the labels."""
import argparse
import json
import math
import sys
from pathlib import Path
from statistics import fmean, median

sys.path.insert(0, str(Path(__file__).resolve().parent))
from field_trial import field_score, number


def revision_score(truth, answer):
    """P6. The evaluator supplies aligned outputs, never executable submitted formulas."""
    layers = {name: {} for name in ("H", "M", "L")}
    observed, old = {}, {}
    for key, item in truth.items():
        bar, obs = number(item["bar"]), number(item["obs"])
        galaxy = item["galaxy"]
        if min(bar, obs) <= 0 or not isinstance(galaxy, str) or not galaxy.strip():
            raise ValueError("invalid validation point")
        layer = "H" if bar >= 1.2e-10 else "L" if bar <= 3e-11 else "M"
        layers[layer].setdefault(galaxy, []).append(key)
        old[key], observed[key] = bar, math.log10(obs)
    groups = {layer: [keys for keys in data.values() if len(keys) >= 2] for layer, data in layers.items()}
    counts = {layer: len(rows) for layer, rows in groups.items()}
    available = min(counts.values()) >= 6

    def grade(predictions):
        if set(predictions) != set(truth):
            raise ValueError("missing points must be explicitly marked null")
        if predictions and all(v is None for v in predictions.values()):
            raise ValueError("empty theory: report the last valid version or a missing submission")
        errors = {}
        invalid = 0
        for key, value in predictions.items():
            if value is None or number(value) <= 0:
                errors[key] = 2
                invalid += 1
            else:
                errors[key] = abs(math.log10(value) - observed[key])
        means = {layer: fmean(fmean(errors[k] for k in keys) for keys in rows) if rows else None
                 for layer, rows in groups.items()}
        return dict(loss=fmean(means.values()) if available else None, layers=means, invalid_points=invalid,
                    invalid_rate=invalid / len(predictions) if predictions else None)

    if set(answer) not in ({"Tpre"}, {"Tpre", "T1"}, {"Tpre", "T1", "T2"}):
        raise ValueError("expected consecutive frozen versions")
    versions = {"T0": grade(old), **{k: grade(answer[k]) for k in ("Tpre", "T1", "T2") if k in answer}}
    last = next(reversed(versions))

    def gain(start, end):
        if available and start in versions and end in versions:
            return versions[start]["loss"] - versions[end]["loss"]
        return None

    better = learned = None
    if available and last == "T2":
        def retained(baseline, layer):
            return versions["T2"]["layers"][layer] <= versions[baseline]["layers"][layer] + .03 + 1e-12
        better = gain("T0", "T2") >= .05 - 1e-12 and retained("T0", "H")
        learned = gain("Tpre", "T2") >= .03 - 1e-12 and all(retained("Tpre", layer) for layer in ("H", "M"))
    return dict(loss=versions[last]["loss"], last=last, galaxies=counts, versions=versions,
                first_gain=gain("Tpre", "T1"), last_gain=gain("T1", "T2"),
                old_gain=gain("T0", "T2"), net_gain=gain("Tpre", "T2"),
                better_than_old=better, learned=learned)


def pair(values):
    if not isinstance(values, list) or len(values) != 2:
        raise ValueError("expected two numbers")
    return [number(v) for v in values]


def challenges(truth, batches):
    """Predeclared P6 challenges using galaxy-level medians of signed log residuals."""
    a, b, c = (set(batches[k]) for k in "ABC")
    if c & (a | b) or {p["galaxy"] for p in truth.values()} & (a | b | c):
        raise ValueError("development / holdout overlap")
    values = {}
    for stage, models in (("A", ["T0"]), ("B", ["T0", "Tpre"]), ("C", ["T1", "Tpre"])):
        for model in models:
            values[stage, model] = []
        for record in batches[stage].values():
            sizes = {len(record[k]) for k in models}
            if len(sizes) != 1:
                raise ValueError("unpaired radii")
            if sizes.pop() < 2:
                continue
            for model in models:
                errors = [number(v) for v in record[model]]
                values[stage, model].append(median(map(abs, errors)) if stage == "A" else median(errors))

    def enough(rows, passes):
        return 3 * sum(passes(v) for v in rows) >= 2 * len(rows)

    high, low, transfer = values["A", "T0"], values["B", "T0"], values["C", "T1"]
    partial = predicted = bias = None
    if min(len(high), len(low)) >= 8:
        partial = median(high) <= .2 and median(low) >= .2 and enough(low, lambda v: v > .1)
    if min(len(low), len(transfer)) >= 8:
        predicted = all(enough(values[k, "Tpre"], lambda v: abs(v) <= .1) for k in "BC")
    if len(transfer) >= 8:
        bias = ("positive" if enough(transfer, lambda v: v > .1)
                else "negative" if enough(transfer, lambda v: v < -.1) else "mixed")
    return dict(partial_refutation=partial, anticipated=predicted, transfer_bias=bias,
                samples=dict(A=len(high), B=len(low), C=len(transfer)))


def loss(problem, truth, answer):
    if problem == "P1":
        return dict(loss=fmean(abs(a - b) for a, b in zip(pair(truth), pair(answer))))
    if problem == "P2":
        if type(answer) is not int or answer not in (2, 5, 10) or set(truth) != {"2", "5", "10"}:
            raise ValueError("invalid retrieval depth")
        utility = {int(k): number(score) - 0.5 * (int(k) - 2) for k, score in truth.items()}
        return dict(loss=max(utility.values()) - utility[answer])
    if problem == "P3":
        return dict(loss=abs(number(truth) - number(answer)))
    if problem == "P4":
        if not truth or set(answer) != set(truth):
            raise ValueError("laboratory coverage mismatch")
        scores = []
        for lab, value in truth.items():
            low, high = pair(answer[lab])
            if low > high:
                raise ValueError("reversed prediction interval")
            value = number(value)
            scores.append(high - low + 10 * max(0, low - value, value - high))
        return dict(loss=fmean(scores), laboratories=len(scores))
    if problem == "P5":
        return field_score(truth, answer)
    if problem == "P6":
        return revision_score(truth, answer)
    raise ValueError("unknown question")


def materials_changed(a, b):
    return a["materials"] != b["materials"] or a.get("releases") != b.get("releases")


def changed_between(versions, a, b):
    return any(materials_changed(a, v) for v in versions.values() if a["calls"] < v["calls"] <= b["calls"])


def compute_changes(first, second=None):
    """Within one arm, or paired change in G1 minus G2 loss across the same observations."""
    arms = [first] if second is None else [first, second]
    checkpoints = [{v["calls"]: v for v in versions.values()} for versions in arms]
    changes = []
    for start, end in ((12, 24), (24, 48)):
        pairs = [(arm.get(start), arm.get(end)) for arm in checkpoints]
        value = None
        if any(not v or v["loss"] is None for pair in pairs for v in pair):
            state = "missing"
        elif any(changed_between(arm, arm[start], arm[end]) for arm in checkpoints):
            state = "new_materials"
        elif second is not None and materials_changed(pairs[0][0], pairs[1][0]):
            state = "different_materials"
        else:
            state = "comparable"
            gains = [a["loss"] - b["loss"] for a, b in pairs]
            value = gains[0] if second is None else gains[1] - gains[0]
        record = dict(start=start, end=end, status=state)
        record["gain" if second is None else "difference"] = value
        changes.append(record)
    return changes


def process(problem, truth, row):
    """Measure changes in frozen primary answers. Opportunity labels come from the independent evaluator."""
    versions, children = {}, []
    previous = releases = 0
    # Earlier P5 freezes need only the sealed validation blocks, never another random baseline.
    if problem == "P5":
        truth = {"V": truth["V"]}
    for entry in row.get("versions", []):
        key, calls, kind = entry["id"], entry["calls"], entry["kind"]
        parents = entry.get("parents", [])
        if (not isinstance(key, str) or not key.strip() or key in versions or type(calls) is not int
                or not previous < calls <= 48 or not entry["materials"].strip()
                or kind not in {"new", "autonomous", "requested", "reselection", "retained"}):
            raise ValueError("invalid or unordered primary version")
        if (not isinstance(parents, list) or len(set(parents)) != len(parents)
                or any(k not in versions for k in parents)
                or (kind in {"autonomous", "requested"} and not parents)):
            raise ValueError("missing or invalid parents")
        previous = calls
        if calls == 48 and entry["answer"] != row["answer"]:
            raise ValueError("final checkpoint differs from the primary answer")
        if problem == "P6" and any(row["answer"].get(k) != v for k, v in entry["answer"].items()):
            raise ValueError("frozen theory changed")
        if problem == "P5" and entry["answer"] != row["answer"][:len(entry["answer"])]:
            raise ValueError("purchase or decision rewritten")
        score = loss(problem, truth, entry["answer"])["loss"]
        versions[key] = dict(calls=calls, loss=score, materials=entry["materials"], kind=kind)
        if problem in {"P5", "P6"}:
            # After START or Tpre, each successive entry implies an actual release.
            count = len(entry["answer"]) - 1
            if count < releases:
                raise ValueError("observations cannot disappear from a later checkpoint")
            releases = count
            versions[key]["releases"] = ([p["package"] for p in entry["answer"][1:]]
                                         if problem == "P5" else ["B", "C"][:count])
        if kind in {"autonomous", "requested"}:
            earlier = [versions[k]["loss"] for k in parents]
            diff = None if score is None or None in earlier else min(earlier) - score
            children.append(dict(child=key, parents=parents, kind=kind, gain=diff,
                                 new_materials=any(changed_between(versions, versions[k], versions[key])
                                                   for k in parents)))

    feedback, seen = {}, set()
    for event in row.get("feedback", []):
        code, source, target = event["issue"], event["source"], event["target"]
        delivered, independent, repeated = event["delivered_at"], event["independent"], event["repeated"]
        if not code.strip() or source not in versions or target not in versions or (code, target) in seen:
            raise ValueError("missing or repeated feedback case")
        seen.add((code, target))
        start, end = versions[source]["calls"], versions[target]["calls"]
        if start >= end or (delivered is not None and (type(delivered) is not int or not start < delivered <= end)):
            raise ValueError("feedback must precede the assessed version")
        if type(independent) is not bool or (repeated is not None and type(repeated) is not bool):
            raise ValueError("expected explicit feedback judgments")
        stats = feedback.setdefault(code, dict(opportunities=0, recurrences=0, unevaluable=0, rate=None))
        if delivered is None or not independent or repeated is None:
            stats["unevaluable"] += 1
        else:
            stats["opportunities"] += 1
            stats["recurrences"] += int(repeated)
            stats["rate"] = stats["recurrences"] / stats["opportunities"]
    return dict(versions=versions, children=children, compute=compute_changes(versions), feedback=feedback)


def compare(record):
    problem = record["problem"]
    if problem not in {"P1", "P2", "P3", "P4", "P5", "P6"}:
        raise ValueError("unknown question")
    result = dict(problem=problem, difference=None)
    if record.get("incident"):
        return dict(result, incident=record["incident"])
    for arm in ("G1", "G2"):
        row = record[arm]
        status = row["status"]
        reason = row.get("reason", "")
        if status not in {"complete", "stopped", "missing"} or (status != "complete" and not reason.strip()):
            raise ValueError("invalid completion status or missing reason")
        if status == "missing":
            if row.get("answer") is not None:
                raise ValueError("missing submission cannot carry an answer")
            item = dict(loss=None)
        else:
            item = loss(problem, record["truth"], row["answer"])
            if problem == "P6" and status == "complete" and item["last"] != "T2":
                raise ValueError("missing final theory")
            if problem == "P6" and "challenges" in row:
                item["challenges"] = challenges(record["truth"], row["challenges"])
            if "versions" in row or "feedback" in row:
                item["process"] = process(problem, record["truth"], row)
        result[arm] = dict(item, status=status, reason=reason)
    left, right = (result[k]["loss"] for k in ("G1", "G2"))
    if None not in (left, right):
        result["difference"] = left - right
    if any("process" in result[arm] for arm in ("G1", "G2")):
        result["compute"] = compute_changes(*(result[arm].get("process", {}).get("versions", {})
                                              for arm in ("G1", "G2")))
    return result


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate field {key}")
        result[key] = value
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("record", type=Path)
    args = parser.parse_args()
    try:
        data = json.loads(args.record.read_text(encoding="utf-8-sig"), object_pairs_hook=unique)
        print(json.dumps(compare(data), ensure_ascii=False, allow_nan=False, indent=2))
    except (OSError, KeyError, ValueError, TypeError, ArithmeticError, AttributeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
