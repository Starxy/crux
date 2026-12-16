"""Natural research plans must survive unavailable, irrelevant and restricted search."""
import tempfile
from pathlib import Path

from test_methods import Scenario, STUDY
from test_evidence import HostLookup
from ledger import transaction
from library import intake
from report import audit, report
from supervisor import check_study


class Discovery(HostLookup):
    purpose = "discovery"
    include_support = True

    def reply(self, packet):
        result = super().reply(packet)
        if packet["action"] == "plan":
            if "task_type" in packet["schema"]["properties"]:
                result["task_type"] = packet["inputs"]["study"].get("task_type", self.purpose)
            result["routes"][0]["methods"] = ["literature"]
        if packet["action"] == "full" and self.include_support:
            result["evidence"].append(dict(source="s", quote="读数为 6", support="observed value",
                                           subject="necessary", claim="observed 6", stance="supports"))
        if packet["action"] == "decide" and packet["inputs"]["allocation"]["concurrent"]:
            result["choice"] = "wait"
        return result


class DiscoveryTests(Scenario):
    def test_open_discovery_reviews_actual_prior_work_and_underlying_evidence_by_default(self):
        self.start(dict(STUDY, goal="寻找解释首读漂移的新机制并设计实验"), budget=24)
        snap = self.play(Discovery("working"))
        actions = [c["packet"]["action"] for c in snap["calls"]]
        self.assertEqual(actions[:3], ["plan", "discover", "confirm"])
        self.assertEqual(actions.count("full"), 2)
        self.assertLess(max(i for i, a in enumerate(actions) if a == "full"), actions.index("vote"))
        self.assertEqual(snap["samples"][-1]["eligible"], ["H000001", "H000002"])
        self.assertEqual(snap["state"]["research"]["requirements"], ["novelty", "sources"])
        self.assertEqual(audit(snap)["revisions"][-1]["task_type"], "discovery")
        self.assertIn("开放式科学发现", report(snap))
        self.assertTrue(self.inputs(snap, "overview"))

    def test_literature_route_without_a_fixed_dataset_cannot_silently_skip_evidence(self):
        class Uncertain(Discovery):
            purpose = "analysis"

            def reply(self, packet):
                row = super().reply(packet)
                if "forecasts" in row:
                    row["forecasts"] = []
                return row
        self.start(dict(STUDY, goal="有哪些可检验的竞争性解释？", cases={}))
        snap = self.play(Uncertain("missing_tool"))
        self.assertTrue(self.inputs(snap, "discover"))
        self.assertFalse(snap["samples"][-1]["eligible"])
        self.assertEqual(snap["status"]["status"], "insufficient")
        self.assertTrue(self.inputs(snap, "overview"))

    def test_a_precedent_alone_or_an_unverified_lookup_is_insufficient(self):
        for condition, support in [("working", False), ("missing_tool", True), ("same_context", True),
                                   ("different_quote", True)]:
            with self.subTest(condition=condition, support=support):
                self.start(budget=24)
                worker = Discovery(condition)
                worker.include_support = support
                snap = self.play(worker)
                self.assertFalse(self.inputs(snap, "vote"))
                self.assertFalse(snap["samples"][-1]["eligible"])
                self.assertTrue(self.inputs(snap, "full"))
                self.assertEqual(snap["status"]["status"], "insufficient")
                self.assertFalse(snap["status"]["pending"])

    def test_pasted_background_cannot_replace_the_reviewed_prior(self):
        class Substituted(Discovery):
            def reply(self, packet):
                result = super().reply(packet)
                if packet["action"] == "full":
                    result["closest"] = "s"
                return result
        self.start(budget=24)
        run = self.play(Substituted("working"))
        self.assertFalse(run["samples"][-1]["eligible"])
        self.assertIn("先例", report(run))

    def test_in_scope_local_search_can_satisfy_discovery_without_a_network_call(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "prior.md").write_text("Study 1: shared data", encoding="utf-8")
            study = dict(STUDY, sources=dict(STUDY["sources"]), task_type="discovery")
            intake(study, root, ["prior.md"], "shared")
        self.start(study, budget=24)
        snap = self.play(Discovery("missing_tool"))
        self.assertFalse(self.inputs(snap, "discover"))
        self.assertEqual(len(self.inputs(snap, "full")), 2)
        self.assertEqual(len(snap["samples"][-1]["eligible"]), 2)
        self.assertIn("开放式科学发现", report(snap, brief=True))

    def test_an_empty_novelty_explanation_cannot_be_rescued_by_an_admit_vote(self):
        class Unknown(Discovery):
            def reply(self, packet):
                result = super().reply(packet)
                if packet["action"] == "full":
                    result.update(scope="unknown", increment="待核")
                return result
        self.start(budget=24)
        run = self.play(Unknown("working"))
        self.assertFalse(run["samples"][-1]["eligible"])
        self.assertIn("查新范围", report(run))

    def test_audit_reconstructs_the_separation_of_the_two_lookups(self):
        self.start(budget=24)
        snap = self.play(Discovery("working"))
        discover, confirm = snap["calls"][1:3]
        confirm["receipt"]["context"] = discover["receipt"]["context"]
        event = next(e["data"] for e in snap["events"] if e["kind"] == "result"
                     and e["data"]["call"] == confirm["id"])
        event["receipt"] = confirm["receipt"]
        with self.assertRaisesRegex(ValueError, "corroboration"):
            audit(snap)

    def test_bounded_formal_and_fixed_analysis_stay_light_but_keep_explicit_requirements(self):
        for task in ("bounded", "formal", "analysis"):
            self.start(dict(STUDY, task_type=task))
            run = self.play(Discovery("working"))
            self.assertFalse(self.inputs(run, "discover"))
            self.assertFalse(self.inputs(run, "full"))
            self.assertTrue(self.inputs(run, "vote"))
        self.start(dict(STUDY, task_type="bounded", requirements=["sources"]))
        run = self.play(Discovery("working"))
        self.assertFalse(self.inputs(run, "discover"))
        self.assertEqual(len(self.inputs(run, "full")), 2)

    def test_researcher_may_change_scope_without_reinterpreting_old_scores(self):
        with self.assertRaisesRegex(ValueError, "task_type"):
            check_study(dict(STUDY, task_type="automatic"))
        self.start(dict(STUDY, task_type="analysis"), budget=60)
        first = self.play(Discovery("working"))
        with transaction(self.folder) as tx:
            self.flow.change(tx, {"task_type": "discovery"})
        more = self.play(Discovery("missing_tool"))
        self.assertEqual(more["calls"][:len(first["calls"])], first["calls"])
        self.assertEqual(more["state"]["revision"], 2)
        self.assertFalse(more["samples"][-1]["eligible"])
        self.assertEqual([v["task_type"] for v in audit(more)["revisions"]], ["analysis", "discovery"])
