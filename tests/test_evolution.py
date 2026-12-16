"""Exercise autonomous choices and their actual lineage through the worker boundary."""
from test_methods import Scenario, Scripted
from ledger import encode
from report import audit, report


class EvolutionTests(Scenario):
    def test_repeated_lead_with_a_testable_objection_changes_advice_and_reaches_child(self):
        class Follow(Scripted):
            def reply(self, packet):
                answer = super().reply(packet)
                if packet["action"] == "decide":
                    inputs = packet["inputs"]
                    if len(inputs["previous_decisions"]) == 1:
                        answer.update(choice=inputs["predecision"]["suggested"],
                                      reason="isolate sampling from lag", focus="repeat pulses")
                return answer

        self.start(workers=1, budget=38)
        snap = self.play(Follow(["observation/H000002"]))
        turn = self.inputs(snap, "decide")[1]
        self.assertEqual(turn["predecision"]["suggested"], "evolve/H000001")
        lead = turn["progress"]["leader_history"]["H000001"]
        self.assertEqual(lead["wins"], ["M0001"])
        self.assertEqual(lead["previous_decisions"], 1)
        self.assertEqual(lead["issue"], "measurement")
        self.assertEqual(turn["reviews"]["H000001"]["objection"], "sparse")
        child = self.inputs(snap, "evolve")[0]
        self.assertEqual(child["selection"]["reason"], "isolate sampling from lag")
        self.assertEqual(child["selection"]["leaders"], {"H000001": lead})
        self.assertIn("falsify lag", encode(child["critiques"]))
        self.assertEqual(child["reviews"]["H000001"]["objection"], "sparse")
        task = audit(snap)["allocation"]["outcomes"][1]["tasks"][0]
        self.assertEqual(task["proposal"], "H000003")
        trace = task["evolution"]
        self.assertEqual(trace["parents"], ["H000001"])
        self.assertEqual(trace["change"], "new control")
        self.assertEqual(trace["reviews"][0]["method"], "review")
        self.assertEqual(trace["matches"][0]["id"], "M0002")
        self.assertEqual(trace["matches"][0]["winner"], "H000003")
        self.assertIn("prediction", trace["changed_fields"]["H000001"])
        self.assertIn("选父依据", report(snap))
        self.assertNotIn("leader_history", encode(self.inputs(snap, "vote")))

    def test_early_pair_remains_available_for_composition_and_both_parents_are_recorded(self):
        class Pool(Scripted):
            def reply(self, packet):
                answer = super().reply(packet)
                if answer.get("choice") == "expand":
                    answer["focus"] = f"variant {packet['inputs']['progress']['games']}"
                if packet["action"] == "decide" and packet["inputs"]["progress"]["games"] == 5:
                    if "combine/H000001/H000002" in packet["inputs"]["choices"]:
                        answer["choice"] = "combine/H000001/H000002"
                return answer
        self.start(workers=1, budget=75)
        snap = self.play(Pool(["expand"] * 4))
        turn = self.inputs(snap, "decide")[4]
        self.assertIn("combine/H000001/H000002", turn["choices"])
        child = self.inputs(snap, "evolve")[0]
        self.assertEqual(set(child["parents"]), {"H000001", "H000002"})
        self.assertIn("combine", child["methods"])
        trace = audit(snap)["allocation"]["outcomes"][4]["tasks"][0]["evolution"]
        self.assertEqual(set(trace["changed_fields"]), set(child["parents"]))
        self.assertIn(trace["matches"][0]["pair"][0], child["parents"])

    def test_duplicate_versions_cannot_return_as_batch_parents(self):
        self.start(budget=34)
        snap = self.play(Scripted(relation="duplicate"))
        turn = self.inputs(snap, "decide")[0]
        self.assertEqual(turn["allocation"]["parents"], ["H000001"])
        self.assertNotIn("evolve/H000002", turn["choices"])

    def test_a_mixed_batch_preserves_individual_targets_and_never_claims_shared_review_is_independent(self):
        class Team(Scripted):
            def reply(self, packet):
                answer = super().reply(packet)
                if answer.get("choice") == "batch":
                    answer["batch"] = [
                        dict(kind="evolve", target="H000002", focus="alternative control", methods=["diverge"]),
                        dict(kind="evolve", target="H000001", focus="repeat pulses", methods=["simplify"])]
                return answer

            async def complete(self, packet):
                return self.reply(packet), dict(tokens=5, context="same")

        self.start(budget=45)
        snap = self.play(Team(["batch", "finish"]))
        tasks = audit(snap)["allocation"]["outcomes"][0]["tasks"]
        revisions = {t["evolution"]["parents"][0]: t["evolution"] for t in tasks}
        self.assertEqual(revisions["H000002"]["focus"], "alternative control")
        self.assertEqual(revisions["H000002"]["selection"]["leaders"], {})
        self.assertEqual(revisions["H000001"]["focus"], "repeat pulses")
        self.assertEqual(revisions["H000001"]["reviews"][0]["contexts"], "shared")

    def test_ties_do_not_imply_a_winner_or_compel_another_revision(self):
        self.start(workers=1)
        snap = self.play(Scripted(["observation/H000002"], votes=["tie", "tie"]))
        turn = self.inputs(snap, "decide")[-1]
        for lead in turn["progress"]["leader_history"].values():
            self.assertFalse(lead["wins"])
            self.assertFalse(lead["stalled"])
        self.assertFalse(turn["predecision"]["suggested"].startswith("evolve/"))
        self.assertFalse(self.inputs(snap, "evolve"))

    def test_two_defeated_children_surface_stagnation_without_forcing_a_third(self):
        self.start(workers=1, budget=50)
        snap = self.play(Scripted(["leader", "leader", "finish"], votes=["A", "B"] * 3))
        last = self.inputs(snap, "decide")[-1]
        lead = last["progress"]["leader_history"]["H000001"]
        self.assertEqual(lead["failed_children"], ["H000003", "H000004"])
        self.assertTrue(lead["stalled"])
        self.assertFalse(last["predecision"]["suggested"].startswith("evolve/"))
        self.assertIn("evolve/H000001", last["choices"])
        self.assertEqual(len(self.inputs(snap, "evolve")), 2)
        self.assertTrue(self.inputs(snap, "overview"))
