"""Adversarial schedules and external resource limits for the asynchronous loop."""
from test_methods import Scenario
from test_supervisor import Scripted, STUDY
from ledger import transaction, encode
from report import audit, report


class AllocationTests(Scenario):
    def test_automatic_comparisons_reserve_both_votes_and_synthesis(self):
        for cap, action in [(16, "leader"), (18, "leader"), (19, "leader"),
                            (20, "leader"), (24, "branch/H000001")]:
            with self.subTest(cap=cap):
                self.start(budget=cap)
                run = self.play(Scripted([action, "finish"]))
                s = run["state"]
                self.assertLessEqual(s["issued"], cap)
                self.assertTrue(s["research"]["overviews"])
                self.assertEqual(run["status"]["pending"], [])
                self.assertEqual(s["phase"], "complete")
                for game in s["research"]["matches"]:
                    self.assertEqual(set(game["votes"]), {"ab", "ba"})
                if cap in (16, 18, 19, 24):
                    self.assertIn("compare", [item["action"] for item in s["research"]["deferred"]])
                    self.assertIn("延期", report(run))

    def test_extension_resumes_a_deferred_match_and_retains_the_frozen_state(self):
        self.start(budget=18)
        first = self.play(Scripted(["leader", "finish"]))
        with transaction(self.folder) as tx:
            tx.extend(8)
        after = self.play(Scripted())
        self.assertEqual(first["calls"], after["calls"][:len(first["calls"])])
        self.assertEqual(first["samples"][0], after["samples"][0])
        self.assertGreater(len(after["state"]["research"]["matches"]), 1)
        self.assertEqual(after["status"]["status"], "complete")
        self.assertFalse(after["state"]["research"]["deferred"])

    def test_tiny_and_evidence_heavy_studies_do_not_strand_mandatory_successors(self):
        for cap in (2, 3, 4, 6, 8, 10, 12, 14):
            self.start(dict(STUDY, requirements=["observation", "independent"]), budget=cap, workers=4)
            run = self.play(Scripted())
            self.assertLessEqual(run["status"]["usage"]["calls"], cap)
            self.assertEqual(run["status"]["pending"], [], cap)
            self.assertTrue(self.inputs(run, "overview"), cap)
            for batch in run["state"]["research"]["investigations"].values():
                self.assertEqual(batch["capacity"], len(batch["checks"]))
        self.start(budget=2)
        run = self.play(Scripted())
        self.assertEqual(run["status"]["status"], "insufficient")
        with transaction(self.folder) as tx:
            tx.extend(14)
        more = self.play(Scripted())
        self.assertEqual(len(more["state"]["research"]["ideas"]), 2)
        self.assertTrue(more["state"]["research"]["matches"])

    def test_hard_ten_has_a_report_while_a_checkpoint_at_ten_can_carry_live_work(self):
        self.start(budget=10)
        ended = self.play(Scripted())
        self.assertEqual(ended["status"]["pending"], [])
        self.assertFalse(ended["state"]["research"]["matches"])
        self.assertTrue(self.inputs(ended, "overview"))
        self.start(budget=24, points=[10])
        paused = self.play(Scripted(), until=10)
        self.assertEqual(paused["samples"][0]["standings"]["coverage"]["scored_pairs"], 1)
        self.assertTrue(paused["status"]["pending"])

    def test_only_a_new_basis_can_reopen_an_unscored_pair_once(self):
        class Resolved(Scripted):
            def reply(self, packet):
                result = super().reply(packet)
                if packet["action"] == "recheck":
                    result.update(check="counterbalanced phases on a new criterion",
                                  evidence=[dict(source="phases", quote="A B B A", support="balanced")],
                                  reason="resolved sampling ambiguity", disposition="resolved")
                return result
        for worker, expected in [(Scripted, 1), (Resolved, 2)]:
            self.start(dict(STUDY, sources=dict(STUDY["sources"], phases="Order A B B A")))
            run = self.play(worker(["recheck/H000001", "finish"], votes=["A", "A", "A", "B"]))
            games = run["state"]["research"]["matches"]
            self.assertEqual(games[0]["outcome"]["status"], "disputed")
            self.assertEqual(len(games), expected)
            if expected == 2:
                self.assertEqual(games[1]["basis"]["reassessment_of"], "M0001")
                self.assertEqual(games[1]["basis"]["new_evidence"][0]["source"], "phases")
                self.assertEqual(games[1]["outcome"]["winner"], games[1]["pair"][0])
                self.assertEqual(self.inputs(run, "overview")[-1]["progress"]["unsettled"], 0)
                self.assertEqual(run["samples"][-1]["standings"]["coverage"]["scored_pairs"], 1)

    def test_strategy_diversity_error_and_parent_statistics_have_explicit_denominators(self):
        self.start()
        run = self.play(Scripted(["leader", "finish"]))
        progress = self.inputs(run, "overview")[-1]["progress"]
        self.assertEqual(progress["methods"]["premises"]["attempts"], 1)
        self.assertEqual(progress["methods"]["feasibility"]["attempts"], 1)
        self.assertEqual(progress["methods"]["debate"]["admitted"], 1)
        self.assertEqual(progress["families"]["largest_share"], 1)
        self.assertEqual(progress["issues"]["measurement"]["reviews"], 3)
        self.assertEqual(progress["issues"]["measurement"]["candidates"], 3)
        self.assertGreater(progress["issues"]["measurement"]["after_feedback"], 0)
        self.assertEqual(progress["parent_comparisons"]["tested"], 1)
        self.assertEqual(progress["parent_comparisons"]["wins"], 1)
        self.assertEqual(progress["parent_comparisons"]["external"], None)
        self.assertEqual(progress["trend"]["latest"]["games"], 2)
        self.assertEqual(progress["trend"]["latest"]["admitted"], 3)
        self.assertIn("expansion", progress["untried"]["generate"])
        self.assertIn("strategy", audit(run)["revisions"][-1])

    def test_real_dispatch_changes_with_history_but_the_model_may_override(self):
        class Follow(Scripted):
            def __init__(self, critical, override=False):
                super().__init__()
                self.critical, self.override = critical, override

            def reply(self, packet):
                result = super().reply(packet)
                if packet["action"] == "review" and self.critical:
                    result.update(issue="identification", severity="major")
                if packet["action"] == "decide" and not hasattr(self, "decided"):
                    self.decided = True
                    if not self.override:
                        result["choice"] = packet["inputs"]["predecision"]["suggested"]
                return result

        for critical, override, expected in [(False, False, "generate"), (True, False, "decompose"),
                                               (True, True, "overview")]:
            self.start(budget=28)
            run = self.play(Follow(critical, override))
            i = next(i for i, c in enumerate(run["calls"]) if c["packet"]["action"] == "decide")
            self.assertEqual(run["calls"][i+1]["packet"]["action"], expected)
            advice = run["calls"][i]["packet"]["inputs"]["predecision"]
            self.assertTrue(advice["reasons"])
            self.assertEqual(advice["costs"]["expand"], 3)
            self.assertEqual(advice["spendable"], 15)
            self.assertEqual(run["state"]["research"]["decisions"][0]["followed"], not override)
            if not critical:
                self.assertEqual(self.inputs(run, "generate")[-1]["methods"], ["expansion"])

    def test_blocked_generator_allows_a_new_independent_route_before_it_finishes(self):
        for choice in ("route/3", "wait"):
            self.start(workers=8, budget=36)
            worker = Scripted([choice])
            with transaction(self.folder) as tx:
                def take():
                    return tx.claim(self.flow, "fixture")
                def reply(item):
                    out = worker.reply(item["packet"])
                    if item["packet"]["action"] == "plan":
                        out["routes"].append(dict(focus="third angle", methods=["literature"]))
                    tx.complete(self.flow, item["ticket"], out)
                reply(take())
                fast, slow = take(), take()
                reply(fast)
                reply(take())
                action = take()
                self.assertIsNotNone(action)
                self.assertEqual(action["packet"]["action"], "decide")
                info = action["packet"]["inputs"]
                self.assertNotIn("finish", info["choices"])
                self.assertEqual(info["allocation"]["free_slots"], 7)
                self.assertIn("route/3", info["choices"])
                reply(action)
                next_task = take()
                if choice == "wait":
                    self.assertIsNone(next_task)
                else:
                    self.assertEqual(next_task["packet"]["inputs"]["route"], "third angle")
                self.assertEqual(tx.lookup(slow["ticket"])["status"], "running")

    def test_host_can_create_a_mixed_batch_with_distinct_jobs_and_no_budget_drift(self):
        class Team(Scripted):
            def reply(self, packet):
                result = super().reply(packet)
                if result.get("choice") == "batch":
                    result["batch"] = [
                        dict(kind="generate", target="none", focus="second order", methods=["debate"]),
                        dict(kind="evolve", target="H000001", focus="simplify law", methods=["simplify"]),
                        dict(kind="evolve", target="H000002", focus="shift time", methods=["diverge"])]
                return result
        self.start(workers=4, budget=32)
        run = self.play(Team(["batch", "finish"]))
        first = self.inputs(run, "decide")[0]
        self.assertEqual(first["allocation"]["max_batch"], 4)
        self.assertEqual(len(self.inputs(run, "evolve")), 2)
        self.assertEqual(len(run["state"]["research"]["ideas"]), 5)
        self.assertGreaterEqual(audit(run)["peak_inflight"], 3)
        self.assertEqual(run["status"]["pending"], [])
        self.assertTrue(self.inputs(run, "overview"))

    def test_audit_counts_contention_and_decisions_separately_from_weight_changes(self):
        self.start(budget=26, workers=2)
        snap = self.play(Scripted(["branch/H000001", "finish"]))
        data = audit(snap)["allocation"]
        self.assertGreaterEqual(data["contested_dispatches"], 1)
        self.assertEqual(data["decisions"], len(self.inputs(snap, "decide")))
        self.assertEqual(data["overrides"] + data["accepted"], data["decisions"])
        self.assertEqual(data["parallel_decisions"], 0)
        self.assertIn("资源分配", report(snap))


    def test_same_choices_and_budget_learn_from_method_output_when_all_have_been_tried(self):
        for productive in ("debate", "premises"):
            class Outcomes(Scripted):
                expansions = 0

                def reply(self, packet):
                    answer = super().reply(packet)
                    if packet["action"] == "review":
                        work = packet["inputs"]["proposal"]["work"]
                        if productive not in work:
                            answer["contribution"].update(kind="uncertain")
                    if answer.get("choice") == "expand":
                        self.expansions += 1
                        answer.update(focus=f"angle {self.expansions}",
                                      methods=[["expansion"], ["literature"], []][self.expansions - 1])
                    return answer
            self.start(budget=48)
            run = self.play(Outcomes(["expand"] * 3 + ["finish"]))
            choice = self.inputs(run, "decide")[2]
            self.assertEqual(choice["progress"]["untried"]["generate"], [])
            self.assertEqual(choice["predecision"]["methods"]["generate"], productive)
            self.assertEqual(self.inputs(run, "generate")[-1]["methods"], [productive])
            self.assertEqual(choice["progress"]["methods"][productive]["reviewed"], 1)
            self.assertIn("method_basis", choice["predecision"])

    def test_selecting_a_stored_route_preserves_the_fresh_test_and_method_decision(self):
        for chosen in ([], ["premises", "expansion"]):
            class Plan(Scripted):
                def reply(self, packet):
                    row = super().reply(packet)
                    if packet["action"] == "plan":
                        row["routes"].append(dict(focus="nonlinearity", methods=["debate"]))
                    if row.get("choice") == "route/3":
                        row.update(focus="remove the only large input and recheck", methods=chosen)
                    return row

            self.start()
            snap = self.play(Plan(["route/3"]))
            proposal = self.inputs(snap, "generate")[-1]
            self.assertEqual(proposal["route"], "nonlinearity")
            self.assertEqual(proposal["focus"], "remove the only large input and recheck")
            self.assertEqual(proposal["methods"], chosen or ["debate"])
            self.assertNotIn("focus", self.inputs(snap, "generate")[0])
            self.assertNotIn("nonlinearity", str(self.inputs(snap, "generate")[1]))

    def test_decision_trace_distinguishes_a_recommendation_from_jobs_and_later_admission(self):
        self.start(budget=30)
        worker = Scripted(["branch/H000001", "finish"])
        partial = self.play(worker, 13)
        row = audit(partial)["allocation"]["outcomes"][0]
        self.assertEqual(row["choice"], "branch/H000001")
        self.assertEqual({task["action"] for task in row["tasks"]}, {"generate", "evolve"})
        self.assertEqual(sorted(task["status"] for task in row["tasks"]), ["done", "ready"])
        self.assertEqual(sum(t.get("eligible") is True for t in row["tasks"]), 0)
        complete = self.play(worker)
        outcome = audit(complete)["allocation"]["outcomes"][0]
        self.assertEqual({q["proposal"] for q in outcome["tasks"]}, {"H000003", "H000004"})
        self.assertTrue(all(q["eligible"] for q in outcome["tasks"]))
        self.assertEqual([q["job"] for q in outcome["tasks"]], [q["job"] for q in row["tasks"]])
        self.assertIn("直接安排", report(complete))

    def test_parallel_premise_reviews_do_not_give_the_first_route_all_spare_checks(self):
        self.start(dict(STUDY, requirements=["independent", "observation"]), budget=42, workers=2)
        worker = Scripted()
        self.play(worker, 8)
        with transaction(self.folder) as tx:
            items = [tx.claim(self.flow, name) for name in ("first", "second")]
            self.assertEqual([item["packet"]["action"] for item in items], ["decompose"] * 2)
            limits = [item["packet"]["inputs"]["capacity"] for item in items]
            self.assertLessEqual(abs(limits[0] - limits[1]), 1, limits)
            self.assertGreater(min(limits), 2)
            for item in reversed(items):
                tx.complete(self.flow, item["ticket"], worker.reply(item["packet"]))
        done = self.play(worker)
        self.assertEqual(len(self.inputs(done, "verify")), 4)
        self.assertFalse(done["status"]["pending"])
        self.assertTrue(self.inputs(done, "overview"))
