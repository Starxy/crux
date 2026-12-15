"""Conditional predictions are useful even when the evidence does not rank the hypotheses."""
from pathlib import Path
import sys

from test_methods import Scenario
from test_supervisor import Scripted, STUDY
from ledger import digest, transaction
from report import audit, report

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "examples/scaling"))
import recording


class PredictionTests(Scenario):
    def test_unranked_study_reports_shared_answers_and_specific_disagreements_without_rescoring(self):
        _, load = recording.source(ROOT / "examples/scaling/real-v1.json.gz")
        run = load("sequence-1-full")
        original = digest(run)
        row = audit(run)["revisions"][-1]
        self.assertFalse(row["standings"]["groups"])
        summary = row["predictions"]
        self.assertEqual(summary["profiles"], [["H000001"], ["H000003"]])
        self.assertEqual(summary["shared"], {"Q2": "14", "Q5": "16"})
        self.assertEqual(summary["most_separating"], ["Q1", "Q3", "Q4", "Q6"])
        self.assertEqual(summary["differences"]["Q3"], dict(separated_pairs=1, groups=[
            dict(versions=["H000001"], value="18"), dict(versions=["H000003"], value="14")]))
        for brief in (False, True):
            doc = report(run, brief=brief)
            self.assertIn("共同预测", doc)
            self.assertIn("Q2 = 14", doc)
            self.assertIn("Q5 = 16", doc)
            self.assertIn("Q3（a=3, b=3）", doc)
            self.assertIn("H000001 → 18", doc)
            self.assertIn("H000003 → 14", doc)
            self.assertIn("分辨率", doc)
        self.assertEqual(digest(run), original)

    def test_disputed_forecasts_guide_next_observation_but_never_identify_voters_or_force_a_task(self):
        class Worker(Scripted):
            def reply(self, packet):
                result = super().reply(packet)
                if packet["action"] == "generate":
                    value = "2.5" if packet["inputs"]["route"] == "fast" else "4"
                    result["forecasts"] = [dict(case_id="q", value=value)]
                if packet["action"] == "decide":
                    result["focus"] = "核对不在盲测内的阶跃响应"
                return result

        for choice in ("finish", "observation/H000001"):
            with self.subTest(choice=choice):
                self.start()
                run = self.play(Worker([choice, "finish"], votes=["abstain", "abstain"]))
                self.assertEqual(run["state"]["research"]["matches"][0]["outcome"]["status"], "abstain")
                expected = audit(run)["revisions"][-1]["predictions"]
                for action in ("decide", "feedback", "overview"):
                    self.assertEqual(self.inputs(run, action)[0]["predictions"], expected)
                decision = self.inputs(run, "decide")[0]["predecision"]
                self.assertEqual(decision["suggested"], "observation/H000001")
                self.assertIn("q", decision["reasons"][0]["reason"])
                observations = self.inputs(run, "observation")
                self.assertEqual(len(observations), int(choice != "finish"))
                if observations:
                    self.assertEqual(observations[0]["focus"], "核对不在盲测内的阶跃响应")
                for action in ("generate", "opening", "reply", "vote", "review", "neighbors"):
                    self.assertTrue(self.inputs(run, action))
                    for data in self.inputs(run, action):
                        self.assertNotIn("predictions", data)

    def test_equivalent_decimal_profiles_do_not_turn_two_mechanisms_into_two_votes(self):
        _, load = recording.source(ROOT / "examples/scaling/real-v1.json.gz")
        for label, best in (("mixture-1-full", ["Q5", "Q6"]), ("mixture-2-full", ["Q3", "Q4"])):
            run = load(label)
            row = audit(run)["revisions"][-1]
            summary = row["predictions"]
            self.assertEqual(summary["profiles"], [["H000001", "H000002"], ["H000003"]])
            self.assertEqual(summary["pairs"], 1)
            self.assertEqual(summary["most_separating"], best)
            self.assertEqual(summary["differences"][best[0]]["separated_pairs"], 1)
            self.assertEqual(len(row["contributions"]), 3)
            self.assertEqual(len(summary["shared"]), 4)
            self.assertIn("H000001、H000002 →", report(run, brief=True))

    def test_decimal_precision_uncertainty_and_missing_or_mixed_units(self):
        from predictions import contrasts
        from test_tournament import review
        values = {
            "same": ("6", "6.0", "+60e-1"),
            "near": ("9007199254740992", "9007199254740993", "9007199254740992.00000001"),
            "two": ("-.5", "-0.50", ".5"),
            "units": ("6 kg", "6 g", "6"),
            "missing": (None, "0", "0.0"),
            "duplicate": ("1", "1", "1"),
            "bound": ("[2,3]", "2", "3"),
            "special": ("NaN", "inf", "1e9999999999999999999999"),
            "absent": ("unknown", "unknown", "unknown"),
        }
        keys = ["H000001", "H000002", "H000003"]
        r = dict(study=dict(cases=dict.fromkeys(values, "test")), ideas={},
                 reviews={k: [dict(result=review())] for k in keys},
                 edges=[dict(pair=[x, y], relation="contrast") for x in keys for y in keys if x < y])
        for i, key in enumerate(keys):
            forecasts = [dict(case_id=case, value=v[i]) for case, v in values.items() if v[i] is not None]
            if i == 1:
                forecasts.append(dict(case_id="duplicate", value="1"))
                forecasts.reverse()
            r["ideas"][key] = dict(proposal=dict(forecasts=forecasts))
        data = contrasts(r)
        self.assertEqual(data["shared"], {"same": "6"})
        self.assertEqual(data["pairs"], 3)
        self.assertEqual(data["most_separating"], ["near"])
        self.assertEqual(data["differences"]["near"]["separated_pairs"], 3)
        self.assertEqual(data["differences"]["two"]["separated_pairs"], 2)
        self.assertEqual(data["manual"], dict(units=keys[:2], missing=keys[:1], duplicate=keys[1:2],
                                               bound=keys[:1], special=keys, absent=keys))
        r["study"]["cases"] = {"absent": "test"}
        self.assertFalse(contrasts(r)["profiles"])
        self.assertFalse(contrasts(r)["shared"])
        r["study"]["cases"] = {}
        self.assertIsNone(contrasts(r))

    def test_priority_for_a_disputed_pair_requires_their_own_predictions_to_differ(self):
        from predictions import for_pair
        _, load = recording.source(ROOT / "examples/scaling/real-v1.json.gz")
        run = load("sequence-2-full")
        data = audit(run)["revisions"][-1]["predictions"]
        self.assertEqual(data["most_separating"], ["Q3"])
        self.assertEqual(for_pair(data, ["H000001", "H000003"]), ["Q3"])
        self.assertEqual(for_pair(data, ["H000001", "H000002"]), [])  # alias
        run = load("mixture-1-no-meta")
        data = audit(run)["revisions"][-1]["predictions"]
        self.assertEqual(for_pair(data, ["H000001", "H000002"]), [])  # same forecasts
        # Grouping by Q1 separates only one profile from the other two.
        self.assertEqual(data["differences"]["Q1"]["separated_pairs"], 2)
        self.assertEqual(data["differences"]["Q5"]["separated_pairs"], 3)

    def test_withdrawal_and_risk_hold_do_not_recycle_old_predictions(self):
        from predictions import contrasts

        class Equal(Scripted):
            def draft(self, packet):
                result = super().draft(packet)
                if packet["action"] == "generate":
                    result["forecasts"][0]["value"] = "5"
                return result

        self.start(budget=50)
        old = self.play(Equal())
        previous = audit(old)["revisions"][-1]["predictions"]
        self.assertEqual(previous["profiles"], [["H000001", "H000002"]])
        self.assertFalse(previous["most_separating"])
        self.assertIn("无法区分各版本", report(old, brief=True))
        self.assertIsNone(contrasts(dict(old["state"]["research"], holds=[{"job": 2}])))
        with transaction(self.folder) as tx:
            self.flow.change(tx, dict(withdraw=dict(target="H000001", reason="recalibrate")))
        current = self.play(Equal())
        history = audit(current)["revisions"]
        self.assertEqual(history[0]["predictions"], previous)
        self.assertIsNone(history[1]["predictions"])
        self.assertNotIn("共同预测", report(current, brief=True))
        self.assertNotIn("predictions", self.inputs(current, "overview")[-1])

    def test_brief_keeps_large_case_lists_short_and_escapes_markup(self):
        class Many(Scripted):
            def draft(self, packet):
                result = super().draft(packet)
                if packet["action"] == "generate":
                    result["forecasts"] = [dict(case_id=k, value="1" if k[0] == "A" else "unknown")
                                           for k in packet["inputs"]["study"]["cases"]]
                return result
        keys = [f"{letter}{n:03d}" for letter in "AB" for n in range(100)]
        keys.append("[link](path)")
        self.start(dict(STUDY, cases=dict.fromkeys(keys, "a")))
        run = self.play(Many())
        brief = report(run, brief=True)
        full = report(run)
        self.assertNotIn("A099", brief)
        self.assertNotIn("B099", brief)
        self.assertIn("A099", full)
        self.assertIn("B099", full)
        self.assertNotIn("[link](path)", full)
        self.assertIn("94", brief)

    def test_recorded_team_comparisons_are_reproducible_without_loading_outcomes(self):
        from fractions import Fraction
        from itertools import combinations
        from unittest.mock import patch
        import brief
        import matrix
        from predictions import contrasts

        archive = ROOT / "examples/scaling/real-v1.json.gz"
        read = Path.read_text

        def sealed(path, *args, **kwargs):
            self.assertNotEqual(path.name, "outcomes.json")
            return read(path, *args, **kwargs)

        with patch.object(Path, "read_text", sealed):
            text = brief.render(archive)
            partial = brief.render(archive, "mixture-2-no-evolution")
        self.assertEqual(text, (archive.parent / "forecast-comparison.md").read_text(encoding="utf-8"))
        self.assertIn("needs_resolution", partial)
        self.assertNotIn("共同预测", partial)
        n = 0
        for trial, snap in recording.trials(matrix.locked(), *recording.source(archive)):
            if trial[2] == "single":
                continue
            self.assertIn(matrix.label(trial), text)
            self.assertFalse(any("predictions" in call["packet"]["inputs"] for call in snap["calls"]))
            r = snap["state"]["research"]
            data = contrasts(r)
            if not data:
                self.assertEqual(snap["status"]["status"], "needs_resolution")
                continue
            n += 1
            # Independent pair enumeration on rational values, without Decimal or group sizes.
            vectors = set()
            for version in data["eligible"]:
                values = r["ideas"][version]["proposal"]["forecasts"]
                vectors.add(tuple(Fraction(v["value"]) for v in sorted(values, key=lambda r: r["case_id"])))
            pairs = list(combinations(vectors, 2))
            self.assertEqual(len(pairs), data["pairs"])
            for i, case in enumerate(sorted(r["study"]["cases"])):
                count = sum(a[i] != b[i] for a, b in pairs)
                if count:
                    self.assertEqual(data["differences"][case]["separated_pairs"], count)
                else:
                    self.assertIn(case, data["shared"])
        self.assertEqual(n, 11)

    def test_provenance_compares_numerical_value_but_preserves_units_and_the_claimed_mechanism(self):
        from attribution import classify, overlaps

        def proposal(mechanism, numbers):
            return dict(mechanism=mechanism, prediction="first readings", test="repeat",
                        forecasts=[dict(case_id=f"Q{n}", value=value) for n, value in enumerate(numbers)])

        base = proposal("cap at 6", ["6", "10", "0.5"])
        same = proposal("cap at 6.0", ["6.00", "10.0", "5e-1"])
        other = proposal("different mechanism", ["6", "1e1", ".5"])
        different = proposal("cap at 6 kg", ["6 kg", "10", "0.5"])
        self.assertEqual(overlaps(other, {"old": base, "unit": different}), ["old"])
        self.assertEqual(overlaps(same, {"plan": "expect 6, 10, .5", "negative": "−6, 10, 0.5"}), ["plan"])
        review = dict(contribution=dict(kind="new_mechanism", source="none", reason="a new explanation"))
        r = dict(ideas={"H1": dict(proposal=base), "H2": dict(proposal=same, job=2),
                        "H3": dict(proposal=other, job=3)}, edges=[], origins={"H2": {}, "H3": {}},
                 reviews={"H3": [dict(result=review)]})
        self.assertEqual(classify(r, "H2")["kind"], "wording")
        self.assertEqual(classify(r, "H3")["kind"], "new_mechanism")
        r["origins"]["H3"]["plan/1"] = "6.0, 10, 0.5"
        self.assertEqual(classify(r, "H3")["kind"], "uncertain")

    def test_historical_candidate_with_decimal_zeros_gets_a_replay_warning_only(self):
        _, load = recording.source(ROOT / "examples/scaling/real-v1.json.gz")
        run = load("mixture-2-full")
        original = digest(run)
        recorded = run["samples"][-1]["contributions"]["H000002"]
        self.assertEqual(recorded["forecast_overlap"], [])
        reassessed = audit(run)["revisions"][-1]["contributions"]["H000002"]
        self.assertIn("H000001", reassessed["forecast_overlap"])
        self.assertEqual(recorded["kind"], reassessed["kind"])
        self.assertEqual(digest(run), original)

    def test_repeated_unknown_values_are_not_repeated_predictions(self):
        from attribution import overlaps
        for value in ("unknown", "未测", "N/A", "?", "待核", "NaN", "无数据", "未提供"):
            item = dict(forecasts=[dict(case_id="Q1", value="6"), dict(case_id="Q2", value=value)])
            self.assertEqual(overlaps(item, {"H1": item}), [], value)
        up = dict(forecasts=[dict(case_id="Q1", value="higher")])
        self.assertEqual(overlaps(up, {"H1": up}), ["H1"])
