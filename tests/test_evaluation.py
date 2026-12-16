"""Only artificial scores. No model, downloaded data, or actual study labels."""
import runpy
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1] / "examples/research-evaluation"


class Endpoints(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.score = staticmethod(runpy.run_path(str(ROOT / "score.py"))["compare"])

    def pair(self, question, truth, left, right):
        return self.score(dict(problem=question, truth=truth, G1=dict(status="complete", answer=left),
                               G2=dict(status="complete", answer=right)))

    def test_each_task_uses_its_own_lower_is_better_loss(self):
        self.assertEqual(self.pair("P1", [1, -5], [3, -3], [1, -5])["difference"], 2)
        gains = {"2": 60, "5": 63, "10": 64}
        self.assertEqual(self.pair("P2", gains, 2, 5)["difference"], 1.5)
        self.assertEqual(self.pair("P2", gains, 10, 5)["difference"], 1.5)
        self.assertEqual(self.pair("P3", -6, -5, 3)["difference"], -8)
        labs = {"a": 1, "b": 0}
        out = self.pair("P4", labs, {"a": [0, 0], "b": [-1, 1]}, {"a": [0, 2], "b": [-1, 1]})
        self.assertEqual(out["G1"]["loss"], 6)
        self.assertEqual(out["G2"]["loss"], 2)
        self.assertEqual(out["difference"], 4)
        with self.assertRaises(ValueError):
            self.pair("P4", labs, {"a": [0, 0]}, {"a": [0, 2], "b": [-1, 1]})

    def test_absent_submission_and_quarantined_pairs_never_produce_an_effect(self):
        task = dict(problem="P3", truth=0, G1=dict(status="missing", reason="no forecast"),
                    G2=dict(status="stopped", answer=0, reason="time limit"))
        out = self.score(task)
        self.assertIsNone(out["difference"])
        self.assertEqual(out["G2"]["loss"], 0)
        self.assertIsNone(out["G1"]["loss"])
        task.update(incident="wrong release", G1=dict(status="complete", answer=7))
        self.assertIsNone(self.score(task)["difference"])
        for value in (True, float("inf"), None, "1.0"):
            with self.assertRaises(ValueError):
                self.pair("P3", 1, value, 1)

    def test_field_trial_charges_at_reveal_and_keeps_the_last_valid_decision(self):
        values = [[0, 9, 18, 27], [0]*4, [0]*4]
        truth = {"V": {key: values for key in ("v1", "v2", "v3")}}
        first = [dict(package="START", action=[0, 0, 0])]
        later = first + [dict(package="F/U/甲", action=[3, 0, 0]), dict(package="X/W/2", action=None)]
        out = self.pair("P5", truth, first, later)
        self.assertEqual(out["G1"]["loss"], 9)
        self.assertIsNone(out["G1"]["gain_per_point"])
        self.assertEqual(out["G2"]["loss"], 45/16)
        self.assertEqual(out["G2"]["regret"], [9]*5 + [0]*11)
        self.assertEqual(out["G2"]["spent"], 9)
        self.assertEqual(out["G2"]["endpoint_gain"], 9)
        self.assertTrue(out["G2"]["decision_improved"])
        self.assertFalse(out["G2"]["limited_headroom"])
        self.assertEqual(out["G2"]["gain_per_point"], 1)
        self.assertEqual(len(out["G2"]["leave_one_out"]), 3)
        self.assertEqual(len(out["G2"]["individual"]), 3)
        self.assertIsNone(out["G2"]["acquisition"])
        self.assertEqual(out["G2"]["feasible"], 32)
        self.assertEqual(out["G2"]["menu_size"], 74)

    def test_observations_can_hurt_the_decision_and_later_purchases_can_partially_recover(self):
        trend = [[0, 9, 18, 27], [0]*4, [0]*4]
        field = {"V": {key: trend for key in ("v1", "v2", "v3")}}
        start = [dict(package="START", action=[3, 0, 0])]
        changed = start + [dict(package="F/U/甲", action=[1, 0, 0]),
                           dict(package="S/W/甲/1", action=[2, 0, 0]),
                           dict(package="P/W/乙/0/1", action=None)]
        scores = self.pair("P5", field, start, changed)
        self.assertTrue(scores["G2"]["limited_headroom"])
        self.assertFalse(scores["G2"]["decision_improved"])
        self.assertEqual(scores["G2"]["endpoint_regret"], 3)
        self.assertEqual(scores["G1"]["purchases"], [])
        steps = scores["G2"]["purchases"]
        self.assertEqual([p["gain"] for p in steps], [-6, 3, 0])
        self.assertEqual([p["gain_per_point"] for p in steps], [-1.2, 1.5, 0])
        self.assertEqual([p["updated"] for p in steps], [True, True, False])

    def test_exact_unit_improvement_and_initial_headroom_are_inclusive(self):
        # The two mean increases are 7/9 and 16/9. Subtracting rounded means gives less than 1.
        blocks = {str(k): [[12, 12+x, 15+x, 12], [12]*4, [12]*4] for k, x in enumerate((2, 2, 3))}
        first = [dict(package="START", action=[1, 0, 0])]
        second = first + [dict(package="S/U/甲/1", action=[2, 0, 0])]
        result = self.pair("P5", {"V": blocks}, first, second)["G2"]
        self.assertFalse(result["limited_headroom"])
        self.assertTrue(result["decision_improved"])
        self.assertEqual(result["endpoint_gain"], 1)
        # Make the best unchosen allocation better as well, so both endpoint regrets are nonzero.
        for k, table in blocks.items():
            table[0][3] = 19 if k == "2" else 20
        result = self.pair("P5", {"V": blocks}, first, second)["G2"]
        self.assertTrue(result["decision_improved"])
        self.assertEqual(result["endpoint_gain"], 1)

    def test_invalid_packages_costs_and_allocations_are_not_silently_scored(self):
        values = [[0]*4]*3
        truth = {"V": {key: values for key in ("v1", "v2", "v3")}}
        init = [dict(package="START", action=[1, 1, 1])]
        for selection in (["P/U/甲/0/1", "S/U/甲/1"], ["X/W/1", "F/W/丙"], ["P/W/甲/1/1"],
                          ["S/v1/甲/1"], ["F/U/甲", "F/U/乙", "F/U/丙", "S/W/甲/0"]):
            with self.subTest(packages=selection), self.assertRaises(ValueError):
                self.pair("P5", truth, init, init + [dict(package=p, action=[0, 0, 0]) for p in selection])
        for bad in ([1, 1, 3], [False, 1, 2], [2, -1, 1], None):
            with self.assertRaises(ValueError):
                self.pair("P5", truth, init, [dict(package="START", action=bad)])

    def test_useful_sampling_and_improved_decisions_are_different_outcomes(self):
        zero = [[0]*4]*3
        trend = [[0, 9, 18, 27], [0]*4, [0]*4]
        truth = {"V": {key: trend for key in ("v1", "v2", "v3")}, "B1": zero, "U": trend, "W": zero}
        initial = [dict(package="START", action=[0, 0, 0])]
        same = initial + [dict(package="F/U/甲", action=[0, 0, 0])]
        result = self.pair("P5", truth, initial, same)
        self.assertEqual(result["difference"], 0)
        self.assertEqual(result["G2"]["endpoint_gain"], 0)
        audit = result["G2"]["acquisition"]
        self.assertEqual(audit["fixed_no_purchase"], 9)
        self.assertEqual(audit["fixed_actual"], 45/16)
        self.assertEqual(audit["steps"][0]["alternatives"], 5)
        self.assertEqual(audit["steps"][0]["gain"], 9)
        self.assertEqual(audit["steps"][0]["median"], 0)
        self.assertEqual(audit["steps"][0]["missed"], 0)
        self.assertIsNone(result["G1"]["acquisition"]["above_median_rate"])

    def test_each_counterfactual_uses_only_cells_available_at_that_decision(self):
        flat = [[10]*4]*3
        truth = {"V": {key: flat for key in ("v1", "v2", "v3")}, "B1": flat, "U": flat, "W": flat}
        initial = [dict(package="START", action=[0, 0, 0])]
        steps = initial + [dict(package=p, action=[2, 0, 0]) for p in ("X/U/0", "F/W/甲")]
        out = self.pair("P5", truth, initial, steps)["G2"]["acquisition"]
        self.assertEqual([s["alternatives"] for s in out["steps"]], [7, 2])
        self.assertEqual(out["above_median_rate"], 0)
        self.assertEqual(out["fixed_actual"], 0)

    def test_same_schedule_randomization_is_seeded_and_ties_count_half(self):
        flat = [[10]*4]*3
        truth = {"V": {key: flat for key in ("v1", "v2", "v3")}, "B1": flat, "U": flat, "W": flat,
                 "route_seed": "12"*32}
        start = [dict(package="START", action=[0, 0, 0])]
        end = start + [dict(package="F/U/甲", action=[0, 0, 0])]
        result = self.pair("P5", truth, start, end)
        self.assertIsNone(result["G1"]["acquisition"]["random"])
        baseline = result["G2"]["acquisition"]["random"]
        self.assertEqual(baseline["count"], 1000)
        self.assertEqual(baseline["median"], 0)
        self.assertEqual(baseline["win_fraction"], .5)
        self.assertFalse(baseline["meaningful"])
        self.assertEqual(baseline, self.pair("P5", truth, start, end)["G2"]["acquisition"]["random"])
        self.assertNotIn("route_seed", str(result))

    def test_random_route_respects_even_a_mixed_order_and_has_no_overlapping_cells(self):
        field = runpy.run_path(str(ROOT / "field_trial.py"))
        for types in ("XSFSS", "PXXP", "SSSSSSS", "FFF", "XSXX"):
            for i in range(4):
                selected = field["random_packages"](types, bytes(32), i)
                self.assertEqual("".join(k[0] for k in selected), types)
                cells = [c for key in selected for c in field["OFFERS"][key][1]]
                self.assertEqual(len(cells), len(set(cells)))

    @staticmethod
    def galaxies():
        truth, old, accurate = {}, {}, {}
        for layer, bar in [("H", 1.2e-10), ("M", 6e-11), ("L", 3e-11)]:
            for i in range(6):
                for point in range(6 if i == 0 else 2):
                    key = f"{layer}-{i}-{point}"
                    obs = 10 * bar if layer == "L" else bar
                    truth[key] = dict(galaxy=f"V{i}", bar=bar, obs=obs)
                    old[key], accurate[key] = bar, obs
        return truth, old, accurate

    def test_beating_the_old_theory_is_not_automatically_evidence_of_learning(self):
        truth, old, accurate = self.galaxies()
        known = dict(Tpre=accurate, T1=accurate, T2=accurate)
        learned = dict(Tpre=old, T1=accurate, T2=accurate)
        result = self.pair("P6", truth, known, learned)
        self.assertEqual(result["difference"], 0)
        self.assertTrue(result["G1"]["better_than_old"])
        self.assertFalse(result["G1"]["learned"])
        self.assertTrue(result["G2"]["learned"])
        self.assertAlmostEqual(result["G2"]["net_gain"], 1/3)
        self.assertAlmostEqual(result["G2"]["first_gain"], 1/3)

    def test_repeated_radii_do_not_overweight_one_galaxy_and_invalid_predictions_count(self):
        truth, old, accurate = self.galaxies()
        damaged = {k: None if k.startswith("H-0") else v for k, v in accurate.items()}
        result = self.pair("P6", truth, dict(Tpre=old, T1=old, T2=old),
                           dict(Tpre=old, T1=old, T2=damaged))["G2"]
        self.assertAlmostEqual(result["loss"], 2/18)
        self.assertEqual(result["versions"]["T2"]["invalid_points"], 6)
        self.assertAlmostEqual(result["versions"]["T2"]["invalid_rate"], 6 / len(truth))
        self.assertFalse(result["better_than_old"])
        self.assertFalse(result["learned"])
        self.assertLess(result["loss"], result["versions"]["T0"]["loss"])

    def test_an_underpowered_layer_does_not_turn_into_a_perfect_score(self):
        truth, old, accurate = self.galaxies()
        for mapping in (truth, old, accurate):
            del mapping["M-1-1"]
        result = self.pair("P6", truth, dict(Tpre=old, T1=old, T2=old),
                           dict(Tpre=old, T1=accurate, T2=accurate))
        self.assertIsNone(result["difference"])
        self.assertIsNone(result["G2"]["loss"])
        self.assertEqual(result["G2"]["galaxies"]["M"], 5)
        self.assertIsNone(result["G2"]["learned"])

    def test_a_missing_theory_cannot_be_scored_as_pointwise_failures(self):
        truth, old, accurate = self.galaxies()
        answer = dict(Tpre=old, T1=accurate, T2=dict.fromkeys(truth))
        arm = dict(status="complete", answer=answer)
        pair = dict(problem="P6", truth=truth, G1=dict(status="missing", reason="no formula"), G2=arm)
        with self.assertRaisesRegex(ValueError, "empty theory"):
            self.score(pair)
        del answer["T2"]
        arm.update(status="stopped", reason="no final formula")
        result = self.score(pair)["G2"]
        self.assertEqual(result["last"], "T1")
        self.assertEqual(result["loss"], 0)
        self.assertIsNone(result["learned"])

    def test_a_final_checkpoint_cannot_report_a_different_primary_answer(self):
        last = dict(id="v", calls=48, materials="A", kind="new", answer=0)
        row = dict(status="complete", answer=9, versions=[last])
        with self.assertRaisesRegex(ValueError, "final checkpoint"):
            self.score(dict(problem="P3", truth=0, G1=row, G2=row))

    def test_more_compute_is_not_credited_with_new_observations_and_feedback_requires_opportunity(self):
        history = [
            dict(id="v0", calls=12, materials="A", kind="new", answer=5),
            dict(id="v1", calls=24, materials="A", kind="autonomous", answer=3, parents=["v0"]),
            dict(id="v2", calls=48, materials="AB", kind="requested", answer=1, parents=["v1"])]
        feedback = [
            dict(issue="grouping", source="v0", target="v1", delivered_at=18, independent=True, repeated=False),
            dict(issue="grouping", source="v1", target="v2", delivered_at=30, independent=True, repeated=True),
            dict(issue="leakage", source="v0", target="v2", delivered_at=None, independent=True, repeated=False)]
        pair = dict(problem="P3", truth=0, G1=dict(status="missing", reason="interrupted"),
                    G2=dict(status="complete", answer=1, versions=history, feedback=feedback))
        case = self.score(pair)["G2"]["process"]
        self.assertEqual(case["compute"][0]["gain"], 2)
        self.assertIsNone(case["compute"][1]["gain"])
        self.assertEqual(case["compute"][1]["status"], "new_materials")
        self.assertEqual(case["children"][0]["gain"], 2)
        self.assertTrue(case["children"][1]["new_materials"])
        self.assertEqual(case["children"][1]["kind"], "requested")
        self.assertEqual(case["feedback"]["grouping"]["rate"], .5)
        self.assertIsNone(case["feedback"]["leakage"]["rate"])
        feedback[0]["delivered_at"] = 26
        with self.assertRaises(ValueError):
            self.score(pair)
        feedback[0]["delivered_at"] = 18
        feedback.append(feedback[0])
        with self.assertRaises(ValueError):
            self.score(pair)

    def test_absent_checkpoints_are_not_filled_from_the_final_and_reselection_is_not_evolution(self):
        history = [dict(id="v0", calls=12, materials="A", kind="new", answer=3),
                   dict(id="v1", calls=23, materials="A", kind="reselection", answer=2)]
        pair = dict(problem="P3", truth=0, G1=dict(status="complete", answer=1),
                    G2=dict(status="stopped", reason="early", answer=2, versions=history))
        case = self.score(pair)["G2"]["process"]
        self.assertEqual([row["gain"] for row in case["compute"]], [None, None])
        self.assertFalse(case["children"])
        history[0].update(parents=["v1"], kind="autonomous")
        with self.assertRaises(ValueError):
            self.score(pair)

    def test_observed_releases_override_an_unchanged_material_label(self):
        field = {"V": {key: [[0, 9, 18, 27], [0]*4, [0]*4] for key in ("v1", "v2", "v3")}}
        start = [dict(package="START", action=[0, 0, 0])]
        after = start + [dict(package="F/U/甲", action=[3, 0, 0])]
        galaxies, old, accurate = self.galaxies()
        for problem, truth, before, end in (
                ("P5", field, start, after),
                ("P6", galaxies, dict(Tpre=old), dict(Tpre=old, T1=accurate, T2=accurate))):
            with self.subTest(problem=problem):
                history = [dict(id="a", calls=12, materials="same", kind="new", answer=before),
                           dict(id="b", calls=24, materials="same", kind="requested", answer=end, parents=["a"]),
                           dict(id="c", calls=48, materials="same", kind="retained", answer=end)]
                pair = dict(problem=problem, truth=truth, G1=dict(status="missing", reason="no forecast"),
                            G2=dict(status="complete", answer=end, versions=history))
                result = self.score(pair)["G2"]["process"]
                self.assertGreater(result["children"][0]["gain"], 0)
                self.assertTrue(result["children"][0]["new_materials"])
                self.assertEqual(result["compute"][0]["status"], "new_materials")
                self.assertIsNone(result["compute"][0]["gain"])
                self.assertEqual(result["compute"][1]["gain"], 0)
                history[0]["answer"], history[1]["answer"] = end, before
                with self.assertRaises(ValueError):
                    self.score(pair)

    def test_compare_changes_only_when_both_groups_saw_the_same_materials(self):
        def arm(initial, end, label):
            return dict(status="complete", answer=end, versions=[
                dict(id="a", calls=12, materials=label, kind="new", answer=initial),
                dict(id="b", calls=24, materials=label, kind="new", answer=end)])

        pair = dict(problem="P3", truth=0, G1=arm(5, 2, "A"), G2=arm(8, 1, "A"))
        periods = self.score(pair)["compute"]
        self.assertEqual(periods[0], dict(start=12, end=24, status="comparable", difference=4))
        self.assertEqual(periods[1]["status"], "missing")
        self.assertIsNone(periods[1]["difference"])
        pair["G2"] = arm(8, 1, "AB")
        self.assertEqual(self.score(pair)["compute"][0]["status"], "different_materials")
        pair["G2"]["versions"][0]["materials"] = "A"
        self.assertEqual(self.score(pair)["compute"][0]["status"], "new_materials")
        pair["G1"] = dict(status="missing", reason="no answer")
        self.assertIsNone(self.score(pair)["compute"][0]["difference"])

    def test_equal_cost_does_not_mean_matching_observations_across_arms(self):
        field = {"V": {key: [[0]*4]*3 for key in ("v1", "v2", "v3")}}

        def arm(package):
            record = [dict(package="START", action=[0, 0, 0]), dict(package=package, action=[1, 1, 1])]
            return dict(status="complete", answer=record, versions=[
                dict(id=str(c), calls=c, materials="A", kind="new", answer=record) for c in (12, 24)])

        pair = dict(problem="P5", truth=field, G1=arm("S/U/甲/1"), G2=arm("S/W/甲/1"))
        self.assertEqual(self.score(pair)["compute"][0]["status"], "different_materials")
        pair["G2"] = arm("S/U/甲/1")
        self.assertEqual(self.score(pair)["compute"][0]["difference"], 0)

    def test_intermediate_exposure_is_not_hidden_by_restoring_the_first_label(self):
        history = [dict(id=str(c), calls=c, materials=m, kind="new", answer=48-c)
                   for c, m in [(12, "A"), (16, "AB"), (24, "A"), (48, "A")]]
        history[2].update(kind="autonomous", parents=["12"])
        arm = dict(status="complete", answer=0, versions=history)
        result = self.score(dict(problem="P3", truth=0, G1=arm, G2=arm))
        self.assertEqual(result["compute"][0]["status"], "new_materials")
        self.assertTrue(result["G1"]["process"]["children"][0]["new_materials"])
        self.assertIsNone(result["G1"]["process"]["compute"][0]["gain"])
        self.assertEqual(result["G1"]["process"]["compute"][1]["gain"], 24)

    def test_preregistered_challenge_can_be_real_but_already_anticipated(self):
        truth, _, accurate = self.galaxies()
        records = dict(A={f"A{i}": {"T0": [.1, .2]} for i in range(8)},
                       B={f"A{i}": {"T0": [.2, .2], "Tpre": [0, 0]} for i in range(8)},
                       C={f"C{i}": {"T1": [-.2, -.2], "Tpre": [0, 0]} for i in range(8)})
        arm = dict(status="complete", answer=dict(Tpre=accurate, T1=accurate, T2=accurate), challenges=records)
        pair = dict(problem="P6", truth=truth, G1=dict(status="missing", reason="no formula"), G2=arm)
        outcome = self.score(pair)["G2"]["challenges"]
        self.assertTrue(outcome["partial_refutation"])
        self.assertTrue(outcome["anticipated"])
        self.assertEqual(outcome["transfer_bias"], "negative")
        del records["B"]["A7"]
        self.assertIsNone(self.score(pair)["G2"]["challenges"]["partial_refutation"])
        records["B"]["V0"] = records["B"]["A0"]
        with self.assertRaises(ValueError):
            self.score(pair)

    def test_a_later_primary_answer_cannot_rewrite_an_earlier_frozen_formula(self):
        truth, old, accurate = self.galaxies()
        answer = dict(Tpre=accurate, T1=accurate, T2=accurate)
        versions = [dict(id="v0", calls=12, materials="A", kind="new", answer=dict(Tpre=old)),
                    dict(id="v2", calls=48, materials="ABC", kind="requested", answer=answer, parents=["v0"])]
        arm = dict(status="complete", answer=answer, versions=versions)
        with self.assertRaises(ValueError):
            self.score(dict(problem="P6", truth=truth, G1=dict(status="missing", reason="interrupted"), G2=arm))
