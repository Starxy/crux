"""Check the original call records locally before scoring sealed forecasts. Never runs a model."""
import argparse
import gzip
import math
import re
import sys
from pathlib import Path
from statistics import mean

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "skills/co-scientist/scripts"))
from ledger import decode, digest, encode, require
from report import audit


def read(path):
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8-sig") as f:
        return decode(f.read())


def reading(p, x):
    return x + max(-2, min(2, (p - x) / 2))


def verify_sensor(study, observations):
    rows = re.findall(r"\((\d+),(\d+),(\d+)\)", study["sources"]["observations"])
    require(len(rows) == 9 and all(reading(int(p), int(x)) == int(y) for p, x, y in rows),
            "known readings disagree with the generating rule")
    require(observations.keys() == study["cases"].keys(), "held-out cases changed")
    for key, description in study["cases"].items():
        matched = re.fullmatch(r"p=(\d+), x=(\d+)", description)
        require(matched and reading(*map(int, matched.groups())) == observations[key],
                "invalid held-out reading")


def metric(answer, truth):
    forecasts = answer.get("forecasts", []) if answer else []
    if sorted(p["case_id"] for p in forecasts) != sorted(truth):
        return None
    try:
        values = {p["case_id"]: float(p["value"]) for p in forecasts}
    except (ValueError, TypeError, OverflowError):
        return None
    if not all(math.isfinite(x) for x in values.values()):
        return None
    errors = [abs(values[k] - y) for k, y in truth.items()]
    return dict(predictions=values, exact=errors.count(0), mae=mean(errors))


def score(sample, truth):
    if "answer" in sample:
        return dict(single=metric(sample["answer"], truth))
    per_idea = {key: metric(sample["ideas"][key]["proposal"], truth)
                for key in sample.get("eligible", [])}
    table = sample.get("standings") or {}
    leaders = []
    if len(table.get("groups", [])) == 1 and not table["unrated"]:
        group = table["groups"][0]
        leaders = [row["id"] for row in group if row["elo"] == group[0]["elo"]]

    def average(ids):
        if ids and all(per_idea[k] for k in ids):
            return mean(per_idea[k]["mae"] for k in ids)
        return None

    return dict(eligible=per_idea, mean_mae=average(per_idea), leaders=leaders,
                leading_mae=average(leaders), comparisons=table.get("coverage", {}).get("scored_pairs", 0))


def verify(run, mode, study):
    s = run["state"]
    checks = audit(run)
    config = s["config"]
    require(config["mode"] == mode and config["study"] == study
            and config["study_hash"] == digest(study) and s["revision"] == 1
            and not s.get("interventions"), "different problem or intervention")
    require(not checks["status"]["usage"]["active"], "study still has in-flight tasks")
    for call in run["calls"]:
        require(call["packet"]["inputs"]["study"] == study, "changed task materials")
        if call["status"] == "done":
            receipt = call["receipt"]
            require(receipt["provider"] == "codex" and receipt["requested_model"] == config["model"],
                    "mismatched execution settings")
    return checks


def compare(team, solo):
    study = read(HERE / "question.json")
    reports = [verify(team, "team", study), verify(solo, "single", study)]
    model = team["state"]["config"]["model"]
    require(model and model == solo["state"]["config"]["model"], "different model requests")
    require(team["state"]["limit"] == solo["state"]["limit"], "different call limits")
    truth = read(HERE / "revealed.json")["observations"]
    verify_sensor(study, truth)
    rows = {}
    for run, mode in zip((team, solo), ("team", "solo")):
        for sample in run["samples"]:
            count = sample["usage"]["calls"]
            rows.setdefault(count, {})[mode] = dict(tokens=sample["usage"]["reported_tokens"],
                                                   unknown=sample["usage"]["unmetered"],
                                                   **score(sample, truth))
    common_points = sorted(n for n, data in rows.items() if len(data) == 2)
    return dict(requested_model=model, limit=team["state"]["limit"], common_points=common_points,
                scores={str(n): rows[n] for n in sorted(rows)},
                usages=[report["status"]["usage"] for report in reports])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--team", type=Path, default=HERE / "team.json.gz")
    parser.add_argument("--solo", type=Path, default=HERE / "solo.json.gz")
    args = parser.parse_args()
    print(encode(compare(read(args.team), read(args.solo))))


if __name__ == "__main__":
    main()
