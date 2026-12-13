import subprocess
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from crux.experiments import trials
from crux.experiments.pipeline import run
from crux.experiments.session import Session
from crux.files import digest, encode, parse_json, read_json
from tests.cpu import CpuFixture
from tests.test_skills import invoke


class ExecutorTests(CpuFixture, unittest.TestCase):
    def test_real_process_locked_baseline_and_offline_replay(self):
        case = self.case()
        result = parse_json(invoke("experiment", "baseline", *self.args, "--fixture"))
        self.assertEqual(result["phases"]["baseline"]["observed_mae"], [15, 15])
        self.assertEqual(result["approval"], "fixture")
        records = read_json(case.path/"baseline/trials.json")
        self.assertEqual([r["seed"] for r in records], [7, 17])
        self.assertTrue(all(r["status"] == "ok" for r in records))
        self.assertTrue(all(r["target_ids"] == case.rules.subset_validation for r in records))
        self.assertEqual(read_json(case.path/"baseline/snapshot.json")["logs"][0]["exit_code"], 0)
        with patch.object(trials, "capture", side_effect=AssertionError):
            self.assertEqual(run(case, "verify").previous, result["sha256"])
            invoke("experiment", "baseline", *self.args, "--fixture", expected=2)
        file = case.path/"baseline/trials.json"
        file.write_bytes(encode([]))
        hashes = read_json(file.parent/"manifest.json")
        (file.parent/"manifest.json").write_bytes(encode({**hashes, file.name: digest(file.read_bytes())}))
        with self.assertRaisesRegex(ValueError, "differ"):
            run(case, "verify")

    def test_requires_explicit_capability_bound_to_code_and_data(self):
        case = self.case()
        out = self.root / "request.json"
        invoke("experiment", "request", *self.args, out)
        invoke("experiment", "request", *self.args, out, expected=2)
        self.assertFalse(read_json(out)["data_permitted"])
        for args in ((None, False), (out, False), (out, True)):
            with self.assertRaises(ValueError):
                case.authorize(*args)
        with self.assertRaises(ValueError):
            run(case, "baseline")
        self.assertFalse(case.path.exists())
        yes = self.simulated_approval(case)
        self.assertEqual(case.authorize(yes, False)["kind"], "attestation")
        case.code["worker.py"] += b" "
        with self.assertRaisesRegex(ValueError, "scope"):
            case.authorize(yes, False)
        with self.assertRaisesRegex(ValueError, "predictor"):
            trials.capture(case, trials.batch(case, [("x", 3)], "subset")[0])
        self.rules.write_bytes(encode(dict(read_json(self.rules), min_gain=2)))
        invoke("experiment", "baseline", *self.args, "--fixture", expected=2)
        self.refreeze("edited")
        with self.assertRaisesRegex(ValueError, "unchanged"):
            self.case().authorize(None, True)
        with self.assertRaisesRegex(ValueError, "scope"):
            self.case().authorize(yes, False)

    def test_only_allowed_inputs_and_limits(self):
        base = read_json(self.rules)
        for index, delta in enumerate([dict(script="unsafe"), dict(neighbors=[100]),
                                       dict(subset_train=["H01"]), dict(subset_validation=["V01", "V01"]),
                                       dict(expected_mae=[]), dict(baseline_k=7)]):
            with self.subTest(delta=delta):
                self.rules.write_bytes(encode({**base, **delta}))
                self.refreeze(f"attempt-{index}")
                with self.assertRaises(ValueError):
                    self.case()
        self.rules.write_bytes(encode(base))
        plan = read_json(self.plan)
        for index, change in enumerate([dict(baseline_commit="a"*40), dict(primary_metric="score"),
                                        dict(budget={"seconds_per_trial": 6, "trials_per_method": 6}),
                                        dict(budget={"seconds_per_trial": 2, "trials_per_method": 2})]):
            self.plan.write_bytes(encode({**plan, **change}))
            self.refreeze(f"bad-{index}")
            with self.assertRaises(ValueError):
                self.case()

    def test_timeout_implementation_error_and_malformed_prediction(self):
        case = self.case()
        trial = trials.batch(case, [("x", 3)], "subset")[0]
        for effect, status in [
            (subprocess.TimeoutExpired("worker", 1), "timeout"), (OSError(), "implementation_error"),
            (SimpleNamespace(returncode=1, stdout=b"{}", stderr=b"err"), "implementation_error"),
            (SimpleNamespace(returncode=0, stdout=b'{"sums":[1]}', stderr=b""), "evaluation_error"),
            (SimpleNamespace(returncode=0, stdout=b'{"mae":0.0}', stderr=b""), "evaluation_error"),
        ]:
            with patch.object(subprocess, "run", side_effect=[effect]) as proc:
                log = trials.capture(case, trial)
            self.assertEqual(trials.interpret(case, trial, log)["status"], status)
            self.assertEqual(proc.call_args.args[0][1:4], ["-I", "-S", "-B"])
            self.assertEqual(proc.call_args.kwargs["timeout"], 3)
            self.assertFalse(set(proc.call_args.kwargs["env"]) - {"SYSTEMROOT", "WINDIR"})
            data = parse_json(proc.call_args.kwargs["input"].decode())
            self.assertEqual(set(data), {"train", "predict", "space", "k", "seed"})
            self.assertTrue(all(len(v) == 2 for v in data["predict"]))
            self.assertFalse(set(case.split.test) & {r[0] for r in data["train"]})

    def test_trial_cap_and_read_only_verification(self):
        case = self.case()
        history = Session(case, case.authorize(None, True), True)
        batch = trials.batch(case, [("x", 3)], "subset")
        with self.assertRaisesRegex(ValueError, "budget"):
            history.step("baseline", batch*4, lambda _: {}, True)
        with self.assertRaisesRegex(ValueError, "read-only"):
            Session(case, None).step("baseline", batch, lambda _: {}, True)
        with self.assertRaises(ValueError):
            trials.batch(case, [("xz", 2)], "subset")
        self.assertFalse((case.path / "baseline").exists())
