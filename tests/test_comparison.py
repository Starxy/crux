"""Ablation is a property of the run, including continuations and compound actions."""
from test_methods import Scenario
from test_supervisor import Scripted
from ledger import transaction, encode
from protocol import check_answer


class ComparisonTests(Scenario):
    def test_no_evolution_has_neither_parent_actions_nor_an_indirect_batch_path(self):
        self.start(ablate="evolution")
        run = self.play(Scripted(["expand", "finish"]))
        packet = next(c["packet"] for c in run["calls"] if c["packet"]["action"] == "decide")
        data = packet["inputs"]
        self.assertNotIn("evolve", data["predecision"]["methods"])
        self.assertFalse(data["allocation"]["parents"])
        self.assertFalse(any(c.split("/")[0] in ("branch", "combine", "evolve")
                             for c in data["choices"]))
        self.assertIn("batch", data["choices"])
        self.assertEqual(packet["schema"]["properties"]["batch"]["items"]["properties"]["kind"]["enum"],
                         ["generate"])
        answer = Scripted(["batch"]).reply(packet)
        answer["batch"] = [dict(target="none", kind="generate", focus="sample", methods=[]),
                           dict(target="H000001", kind="evolve", focus="child", methods=[])]
        with self.assertRaises(ValueError):
            check_answer(packet, answer)
        self.assertTrue(self.inputs(run, "feedback"))

    def test_no_meta_keeps_a_report_but_no_advice_or_overview_leaks_into_continuation(self):
        class Marker(Scripted):
            def reply(self, packet):
                result = super().reply(packet)
                if packet["action"] == "overview":
                    result["next_test"] = "MARKER_681"
                return result
        self.start(ablate="meta-review")
        first = self.play(Marker(["leader", "finish"]))
        self.assertTrue(self.inputs(first, "evolve"))
        self.assertFalse(self.inputs(first, "feedback"))
        self.assertEqual(len(self.inputs(first, "overview")), 1)
        with transaction(self.folder) as tx:
            tx.extend(22)
        resumed = self.play(Marker(["recall", "expand", "finish"]))
        for call in resumed["calls"][len(first["calls"]):]:
            packet = call["packet"]
            self.assertNotIn("MARKER_681", encode(packet["inputs"]))
            self.assertNotIn("survey", packet["inputs"].get("choices", {}))
            self.assertEqual(packet["feedback_version"], 0)
        self.assertEqual(len(self.inputs(resumed, "overview")), 2)
        self.assertFalse(self.inputs(resumed, "feedback"))

    def test_strong_serial_baseline_can_recover_previous_nonwinning_forecasts(self):
        from supervisor import Single
        self.start(budget=5, workers=1)
        self.flow = Single()
        run = self.play(Scripted())
        last = self.inputs(run, "single")[-1]
        self.assertEqual(len(last["alternatives"]), 3)
        self.assertEqual(last["alternatives"][0]["forecasts"], run["calls"][0]["result"]["forecasts"])
        self.assertEqual(last["previous"], run["calls"][-2]["result"])
