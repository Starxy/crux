"""Rebuild or check this case study's public, metadata-only verification summary."""
from collections import Counter
from pathlib import Path
import argparse
import json
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

from crux.prompts import catalog
from crux.providers import TERRA
from crux.reporting import audit
from crux.review.contracts import digest, read, require, write
from crux.store import Store
from crux.tournament import leaders

RUNS = {"initial":"terra-evaluator-01", "matched_team":"terra-ladder-01/team",
        "matched_single":"terra-ladder-01/single", "coverage":"terra-coverage-02",
        "cli":"codex-structured-01"}


def summarize(path):
    result = {}
    coverage, total = Counter(), Counter()
    for key, folder in RUNS.items():
        with Store(path/folder) as db:
            record, state = audit(db), db.state
            require(state["phase"] == "completed" and not db.unresolved(), "unfinished run")
            spec, used = state["spec"], state["used"]
            require(not used["held"] and record["usage"]["reported_tokens"] == used["tokens"],
                    "incomplete usage")
            if spec["provider"] == "openai":
                require(set(record["reported_models"]) == {TERRA}, "wrong model")
                total.update(requests=used["calls"], tokens=used["tokens"],
                             completed=record["reported_models"][TERRA])
                coverage.update(record["templates"])
            verdicts = Counter(v["verdict"] for log in state["reviews"].values() for r in log
                               if r["kind"] == "evidence_review" for v in r["answer"]["checks"])
            result[key] = {
                "head":record["head"], "inputs":digest(spec), "provider":spec["provider"],
                "mode":spec["mode"], "stop":state["stop"], "calls":used["calls"],
                "models":record["reported_models"], "usage":{k:record["usage"][k] for k in
                    ("input_tokens","output_tokens","reported_tokens","estimated_tokens")},
                "seconds":round(used["seconds"],3), "tasks":record["tasks"],
                "issues":[{"task":r["task"],"error":r["error"]} for r in db.receipts() if r["error"]],
                "methods":{i:h["method"] for i,h in state["ideas"].items()},
                "standings":leaders(state["ideas"]), "outcomes":record["outcomes"],
                "edges":record["edges"], "never_played":record["never_played"],
                "feedback":len(state["feedback"]), "overviews":len(state["overviews"]),
                "drafts":len(state.get("notebook",[])), "templates":record["templates"],
                "quotations":record["by_access"], "unmatched":record["discarded_citations"],
                "citation_judgments":dict(verdicts),
                "checkpoints":[{"budget":p["budget"],"selected":p["selected"],
                                "calls":p["used"]["calls"],"tokens":p["used"]["tokens"]}
                               for p in state.get("series",[])]}
    manifest = catalog()
    note9 = {name:coverage[name] for name,r in manifest.items() if r["note"].startswith("9.")}
    require(all(note9.values()), "incomplete Note 9 coverage")
    return {"case":"2026-12-14","prompt_catalog":digest(manifest), "platform":dict(total),
            "note_9_successes":note9, "runs":result}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,default=ROOT/"workspace")
    parser.add_argument("--write-new",type=Path)
    args = parser.parse_args()
    data = summarize(args.root)
    if args.write_new:
        write(args.write_new,data)
    else:
        require(data == read(ROOT/"examples"/"verification-2026-12-14.json"), "receipt summary differs")
    print(json.dumps(data["platform"]))
