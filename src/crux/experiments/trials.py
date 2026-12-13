"""A single pinned predictor. No command, path or environment supplied by a model."""

import os
import subprocess
import sys
import tempfile
import time
from typing import Literal

from pydantic import Field

from ..files import digest, encode, parse_json
from ..models import Record
from .evaluator import evaluate
from .policy import PREDICTOR, Case, Neighbors


class Trial(Record):
    space: Literal["x", "xz"]
    k: Neighbors
    seed: int
    dataset: Literal["subset", "full"]


class Capture(Record):
    state: Literal["exited", "timeout", "launch_error"]
    exit_code: int | None
    stdout: str | None = Field(default=None, max_length=16384)
    stderr: str | None = Field(default=None, max_length=4096)
    milliseconds: int = Field(ge=0)


def batch(case: Case, methods: list[tuple[str, int]], dataset: str) -> list[Trial]:
    if len(methods) != len(set(methods)) or any(k not in case.rules.neighbors for _, k in methods):
        raise ValueError("method outside the frozen candidate set")
    return [Trial(space=space, k=k, seed=seed, dataset=dataset)
            for space, k in methods for seed in case.plan.seeds]


def partitions(case: Case, trial: Trial) -> tuple[list[str], list[str]]:
    if trial.dataset == "subset":
        return case.rules.subset_train, case.rules.subset_validation
    return case.split.train + case.split.validation, case.split.test


def payload(case: Case, trial: Trial) -> bytes:
    train, targets = partitions(case, trial)
    return encode({
        "space": trial.space, "k": trial.k, "seed": trial.seed,
        "train": [[key, case.rows[key].x, case.rows[key].z, case.rows[key].y] for key in train],
        "predict": [[case.rows[key].x, case.rows[key].z] for key in targets],
    })


def capture(case: Case, trial: Trial) -> Capture:
    code = case.code["worker.py"]
    if digest(code) != PREDICTOR:
        raise ValueError("predictor changed before launch")
    command = [sys.executable, "-I", "-S", "-B", "-c", code.decode("utf-8")]
    env = {k: v for k, v in os.environ.items() if k.upper() in {"SYSTEMROOT", "WINDIR"}}
    options = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
    start = time.monotonic()
    state, exit_code, out, err = "exited", None, b"", b""
    with tempfile.TemporaryDirectory(prefix="crux-trial-") as folder:
        try:
            result = subprocess.run(command, input=payload(case, trial), capture_output=True, cwd=folder,
                                    env=env, timeout=case.plan.budget.seconds_per_trial, **options)
            exit_code, out, err = result.returncode, result.stdout, result.stderr
        except subprocess.TimeoutExpired as exc:
            state, out, err = "timeout", exc.stdout or b"", exc.stderr or b""
        except OSError as exc:
            state, err = "launch_error", type(exc).__name__.encode()
    elapsed = int((time.monotonic() - start) * 1000)
    return Capture(state=state, exit_code=exit_code, stdout=out[:16384].decode("utf-8", "replace").strip() or None,
                   stderr=err[:4096].decode("utf-8", "replace").strip() or None, milliseconds=elapsed)


def interpret(case: Case, trial: Trial, log: Capture) -> dict:
    train, ids = partitions(case, trial)
    mae = None
    if log.state == "timeout":
        status = "timeout"
    elif log.state != "exited" or log.exit_code != 0:
        status = "implementation_error"
    else:
        try:
            mae = evaluate(case, ids, trial.k, parse_json(log.stdout or ""))
            status = "ok"
        except (ValueError, RecursionError):
            status = "evaluation_error"
    return {**trial.model_dump(), "train_ids": train, "target_ids": ids,
            "input_sha256": digest(payload(case, trial)), "status": status, "mae": mae,
            "output_sha256": digest(encode(log.model_dump()))}
