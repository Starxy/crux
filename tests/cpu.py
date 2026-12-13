"""A synthetic project isolated per test. All approval records are test inputs."""

import asyncio
import json
import shutil
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

from crux.adapters.fake import FakeAdapter
from crux.experiments import trials
from crux.experiments.policy import read_case
from crux.experiments.worker import predict
from crux.files import encode, load_inputs
from crux.protocol import freeze
from crux.workflow.runner import start
from tests.test_assessment import spec
from tests.test_contracts import EXAMPLE


def in_process_capture(case, trial):
    """Exercise the real predictor with synthetic inputs without testing process scheduling."""
    payload = json.loads(trials.payload(case, trial))
    return trials.Capture(state="exited", exit_code=0, stdout=json.dumps(predict(**payload)), milliseconds=0)


def in_process(test):
    return patch.object(trials, "capture", new=in_process_capture)(test)


class CpuFixture:
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.demo = self.root / "inputs"
        shutil.copytree(EXAMPLE.parent / "numeric-cpu", self.demo)
        self.plan = self.demo / "plan.json"
        self.rules = self.demo / "rules.json"
        self.setup = spec("ideate", generation={"workers": 1, "ideas_per_worker": 1},
                          evolution={"max_rounds": 0})
        self.setup.inputs = load_inputs(self.demo/"research-goal.md", "cpu", self.demo/"evidence.json", None)
        self.origin, _ = asyncio.run(start(self.root, self.setup, FakeAdapter()))
        self.refreeze("original")

    def refreeze(self, name):
        self.lock = self.root / (name + ".lock.json")
        self.sha = freeze(self.origin, self.plan, self.lock)
        self.args = (self.origin, self.plan, self.lock, "--sha256", self.sha)

    def case(self):
        return read_case(self.origin, self.plan, self.lock, self.sha)

    def simulated_approval(self, case):
        # Positive branch of the attestation protocol, never a real human review.
        out = self.root / "test-attestation.json"
        out.write_bytes(encode(dict(case.request(), reviewer="unit-test-fixture",
                                    reviewed_on=datetime.now(UTC).date().isoformat(),
                                    data_permitted=True, resources_approved=True,
                                    code_reviewed=True, holdout_approved=True)))
        return out
