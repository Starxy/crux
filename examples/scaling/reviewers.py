"""Produce a de-identified review packet and link voluntary ratings without contacting anyone."""
import argparse
import secrets
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import matrix
from ledger import digest, require
from tournament import anonymous

FIELDS = ("claim", "mechanism", "prediction", "test", "falsifier", "limitations", "evidence", "forecasts")
DIMENSIONS = {"correctness": "主张是否与观测和计算一致", "falsifiability": "条件能否区分解释并推翻主张",
              "increment": "相对题面和备选方案是否有可辨认的增量"}


def blind(runs):
    alternatives = {}
    for trial, snap in runs:
        study = snap["state"]["config"]["study"]
        for c in snap["calls"]:
            if c["status"] != "done" or c["packet"]["action"] not in ("generate", "evolve", "single"):
                continue
            answer = anonymous({k: c["result"][k] for k in FIELDS})
            record = dict(study=study, proposal=answer)
            item, origins = alternatives.setdefault(digest(record), (record, []))
            origins.append(dict(trial=matrix.label(trial), call=c["id"]))
    items, mapping = [], {}
    ordered = list(alternatives.values())
    secrets.SystemRandom().shuffle(ordered)
    for item, origins in ordered:
        code = secrets.token_hex(8)
        mapping[code] = origins
        items.append(dict(code=code, **item))
    pack = dict(items=items, dimensions=DIMENSIONS,
                instructions="每项 0–2 分，分别表示缺乏支持、局部支持和充分支持。给出可核查的依据和理由。"
                             "说明独立性、利益冲突和先前是否接触结果、身份或分组，无法评审时可以留出该项。")
    pack["pack"] = digest(pack)
    return pack, dict(pack=pack["pack"], mapping=mapping, checksum=digest(mapping))


def link(pack, private, responses):
    key = digest({k: v for k, v in pack.items() if k != "pack"})
    mapping = private["mapping"]
    require(key == pack["pack"] == private["pack"] and digest(mapping) == private["checksum"]
            and set(mapping) == {i["code"] for i in pack["items"]}, "changed packet or private key")
    ratings, people, covered = [], set(), set()
    for response in responses:
        who = response["reviewer"].strip().casefold()
        require(response["pack"] == key and who and who not in people, "wrong packet or repeated reviewer")
        people.add(who)
        require(type(response["independent"]) is bool and type(response["prior_access"]) is bool
                and response["conflict"].strip(), "declare access, independence and conflicts")
        blind_claim = (response["independent"] and not response["prior_access"] and
                       response["conflict"].strip().lower() == "none")
        seen = set()
        for row in response["ratings"]:
            code = row["code"]
            require(code in mapping and code not in seen, "unknown or repeated review item")
            require(row["reason"].strip() and row["evidence"].strip() and
                    all(type(row[k]) is int and 0 <= row[k] <= 2 for k in DIMENSIONS), "incomplete rating")
            seen.add(code)
            covered.add(code)
            ratings.append(dict(reviewer=response["reviewer"], declared_blind=blind_claim,
                                conflict=response["conflict"], rating=row, locations=mapping[code]))
    return dict(items=len(mapping), missing=len(mapping) - len(covered), reviewers=len(people),
                declared_blind=sum(r["declared_blind"] for r in ratings), ratings=ratings)


def prepare(root, folder):
    plan = matrix.read(root / "manifest.json")
    design = matrix.locked()
    require(plan["lock"] == matrix.read(matrix.HERE / "lock.json"), "different study")

    def runs():
        for trial in matrix.schedule(design):
            snap = matrix.snapshot(root / matrix.label(trial))
            matrix.verify(snap, trial, design, plan)
            yield trial, snap

    pack, private = blind(runs())
    folder.mkdir(parents=True, exist_ok=False)
    public = folder / "review"
    public.mkdir()
    matrix.write(public / "materials.json", pack)
    matrix.write(folder / "private.json", private)
    matrix.write(public / "response-template.json", dict(
        pack=pack["pack"], reviewer="", independent=None, prior_access=None, conflict="",
        ratings=[dict(code=i["code"], reason="", evidence="", correctness=None, falsifiability=None,
                      increment=None) for i in pack["items"]]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    sub = parser.add_subparsers(dest="option", required=True)
    create = sub.add_parser("prepare")
    create.add_argument("matrix", type=Path)
    create.add_argument("output", type=Path)
    collect = sub.add_parser("link")
    collect.add_argument("folder", type=Path)
    collect.add_argument("response", type=Path, nargs="+")
    collect.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    if args.option == "prepare":
        prepare(args.matrix, args.output)
    else:
        matrix.write(args.out, link(matrix.read(args.folder / "review/materials.json"),
                                    matrix.read(args.folder / "private.json"),
                                    [matrix.read(p) for p in args.response]))
