"""Run the sealed evaluation matrix. Default workers fit public training rows offline."""
import argparse
import asyncio
import hashlib
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parents[1] / "skills/co-scientist/scripts"
sys.path[:0] = [str(SCRIPTS), str(HERE)]
from codex_worker import Codex
from dispatcher import drive
from ledger import create, decode, digest, encode, require, transaction
from protocol import OWNERS
from report import audit
from supervisor import Supervisor, check_study

ABLATE = {"no-evolution": "evolution", "no-meta": "meta-review"}


def read(path):
    return decode(path.read_text(encoding="utf-8-sig"))


def write(path, content):
    with path.open("x", encoding="utf-8", newline="\n") as out:
        out.write(encode(content) + "\n")


def sha(path):
    return hashlib.sha256(path.read_text(encoding="utf-8").encode()).hexdigest()


def locked(reveal=False):
    lock = read(HERE / "lock.json")
    names = ["design.json", "protocol.md"] + (["outcomes.json"] if reveal else [])
    for name in names:
        require(lock[name] == sha(HERE / name), f"changed evaluation file: {name}")
    return read(HERE / "design.json")


def schedule(design):
    arms = design["arms"]
    for i, problem in enumerate(design["problems"]):
        for repeat in range(1, design["repeats"] + 1):
            shift = (i * design["repeats"] + repeat - 1) % len(arms)
            for arm in arms[shift:] + arms[:shift]:
                yield problem, repeat, arm


def label(trial):
    return "-".join(map(str, trial))


def question(design, problem):
    task = design["problems"][problem]
    header = task["columns"]
    rows = [",".join([*header, "out"])] + [",".join(map(str, row)) for row in task["observations"]]
    cases = {f"Q{i}": ", ".join(f"{k}={v}" for k, v in zip(header, data, strict=True))
             for i, data in enumerate(task["cases"], 1)}
    return dict(goal=task["goal"], criterion=design["criterion"], cases=cases,
                sources=dict(observations="\n".join(rows)))


def manifest(design, *, codex=False, model=None, profile=None, prefer_mxc=False):
    require(bool(model) == codex and (codex or not (profile or prefer_mxc)), "provider options require --codex and a model")
    files = {p.name: sha(p) for p in SCRIPTS.glob("*.py")}
    return dict(provider="codex" if codex else "fixture", model=model, profile=profile,
                skills=Supervisor().skills, prefer_mxc=prefer_mxc, timeout=600, runtime=digest(files), driver=sha(HERE / "matrix.py"),
                fixture=None if codex else sha(HERE / "fit.py"), lock=read(HERE / "lock.json"),
                schedule=[label(t) for t in schedule(design)])


def settings(design, trial, plan):
    problem, _, arm = trial
    study = question(design, problem)
    check_study(study)
    require(arm in design["arms"], "unknown experimental condition")
    return dict(study=study, study_hash=digest(study), workers=design["workers"],
                mode="team", ablate=ABLATE.get(arm),
                limit=max(design["points"]), points=design["points"], trial=label(trial),
                model=plan["model"], profile=plan["profile"], prefer_mxc=plan.get("prefer_mxc", False),
                manifest=digest(plan), skills=plan["skills"])


def verify(snap, trial, design, plan, *, source_manifest=None):
    s = snap["state"]
    expected = settings(design, trial, plan)
    if source_manifest is not None:
        expected["manifest"] = source_manifest
    config = dict(s["config"])
    config.pop("project")
    config.setdefault("prefer_mxc", False)
    require(config == expected and s["limit"] == expected["limit"] and s["points"] == design["points"]
            and not s.get("interventions") and s["workers"] == expected["workers"],
            "changed trial or resource limit")
    require(snap["events"][0]["data"] == s["config"], "changed configuration")
    checks = audit(snap)
    require(not snap["status"]["usage"]["active"], "tasks still active")
    for call in snap["calls"]:
        packet = call["packet"]
        require(packet["role"] == OWNERS.get(packet["action"]), "unexpected task or role")
        if expected["ablate"] == "evolution":
            require(packet["action"] != "evolve", "unexpected evolution")
        if expected["ablate"] == "meta-review":
            require(packet["action"] != "feedback" and not packet["feedback_version"]
                    and "overview" not in packet["inputs"], "unexpected feedback")
        if call["status"] == "done":
            receipt = call["receipt"]
            require(receipt.get("provider") == plan["provider"] and
                    receipt.get("requested_model") == plan["model"], "provider mismatch")
    return checks


class IsolatedCodex:
    """Task-local files prevent a scratch calculation or draft from identifying a contestant."""
    name = "codex"

    def __init__(self, plan, study):
        self.plan, self.study = plan, study

    async def complete(self, packet):
        with tempfile.TemporaryDirectory(prefix="crux-trial-") as work:
            write(Path(work) / "question.json", self.study)
            worker = Codex(self.plan["model"], project=work, profile=self.plan["profile"],
                           prefer_mxc=self.plan["prefer_mxc"])
            return await worker.complete(packet)


async def execute(folder, design, trial, plan):
    config = settings(design, trial, plan)
    flow = Supervisor()
    require(flow.skills == config["skills"], "method set changed")
    create(folder, dict(config, project="isolated-per-task"))
    if plan["provider"] == "codex":
        worker = IsolatedCodex(plan, config["study"])
    else:
        from fit import TrainingFit
        worker = TrainingFit()
    await drive(folder, flow, worker, timeout=plan["timeout"])
    with transaction(folder, write=False) as tx:
        snap = tx.snapshot()
    verify(snap, trial, design, plan)
    return snap


def snapshot(folder):
    with transaction(folder, write=False) as tx:
        return tx.snapshot()


async def run(args):
    design = locked()
    plan = manifest(design, codex=args.codex, model=args.model, profile=args.profile,
                    prefer_mxc=args.prefer_mxc)
    budget = len(plan["schedule"]) * max(design["points"])
    if args.codex:
        require(args.max_calls is not None and args.max_calls >= budget,
                f"the full matrix needs authorization for up to {budget} outer calls")
    root = args.folder
    if args.resume:
        require(read(root / "manifest.json") == plan, "a different study, provider or version")
    else:
        root.mkdir(parents=True, exist_ok=False)
        write(root / "manifest.json", plan)
    for trial in schedule(design):
        path = root / label(trial)
        if path.exists():
            require(args.resume, "unexpected existing trial")
            snap = snapshot(path)
            verify(snap, trial, design, plan)
        else:
            print("starting", label(trial), flush=True)
            snap = await execute(path, design, trial, plan)
        print(label(trial), snap["status"]["status"], len(snap["calls"]), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--resume", action="store_true", help="only launch trials that never started")
    parser.add_argument("--codex", action="store_true", help="use the signed-in CLI, consumes quota")
    parser.add_argument("--model")
    parser.add_argument("--profile")
    parser.add_argument("--prefer-mxc", action="store_true")
    parser.add_argument("--max-calls", type=int, help="authorized cap for the whole matrix")
    asyncio.run(run(parser.parse_args()))
