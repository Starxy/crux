"""Auditable expert interventions at a drained, explicit pause."""
from .config import no_secrets
from .review.contracts import fields, require, string
from .science import Research


def steer(db, submission):
    no_secrets(submission)
    require(isinstance(submission, dict), "expected one intervention")
    action = submission.get("action")
    require(action in ("direction", "idea", "review", "select"), "unknown intervention")
    fields(submission, "action text id" if action in ("review","select") else "action text",
           "intervention")
    note = string(submission["text"], "text")
    require(len(note) <= 6000, "intervention too long")
    with db.transaction():
        s = db.state
        require(not s["spec"].get("checkpoints"), "frozen experiment protocol")
        require(s["spec"]["mode"] == "team" and s.get("plan"), "requires an existing team plan")
        require(not db.unresolved(), "first resolve interrupted requests")
        i = submission.get("id")
        if action == "select":
            require(s["phase"] in {"completed","insufficient"}, "final selection only after the run")
            require(i in s["ideas"], "unknown proposal")
        else:
            require(s["phase"] == "paused", "pause the run first")
            # Do not change a judge's evidence in the middle of a paired assessment.
            require(all(m["closed"] for m in s["comparisons"].values()),
                    "finish this comparison before changing inputs")
            require(not any(j.kind in {"strategy","overview","meta"} for j in db.pending()),
                    "finish the pending synthesis or decision first")
        row = {**submission, "after_match":len(s["matches"]), "epoch":s["epoch"]}
        s["expert"].append(row)
        db.event("expert", submission=row)
        if action == "direction":
            s["direction"].append(note)
            s["feedback_pending"] = True
        if action == "idea":
            hid = Research(db).issue("expert", expert=note)
            db.event("scientist_proposal", hid=hid)
        if action == "review":
            require(i in s["ideas"], "unknown proposal")
            s["reviews"][i].append({"kind":"expert_review", "key":f"expert:{len(s['expert'])}",
                                    "answer":{"critique":note}, "epoch":s["epoch"]})
            s["feedback_pending"] = True
        return row
