"""Historical retrieval, provenance, disagreement and scientist input through the loop."""
from test_methods import Scenario
from test_supervisor import Scripted, STUDY, idea
from ledger import transaction, encode
from report import audit, report


class Marked(Scripted):
    def reply(self, packet):
        result = super().reply(packet)
        if packet["action"] == "overview":
            result.update(next_test="phase shift 571", limitations="boundary n=3",
                          disagreements="minority 71")
        return result


class MemoryTests(Scenario):
    def test_overview_reaches_both_decision_and_expansion_but_never_a_ballot(self):
        self.start()
        worker = Marked(["finish", "expand", "finish"])
        original = self.play(worker)
        with transaction(self.folder) as tx:
            tx.extend(14)
        later = self.play(worker)
        self.assertEqual(original["calls"], later["calls"][:len(original["calls"])])
        for action in ("decide", "generate"):
            data = self.inputs(later, action)[-1]
            for mark in ("phase shift 571", "boundary n=3", "minority 71"):
                self.assertIn(mark, encode(data["overview"]))
        self.assertNotIn("phase shift 571", encode(self.inputs(later, "vote")))

    def test_expansion_can_request_an_intermediate_overview_without_finishing(self):
        self.start()
        run = self.play(Marked(["survey", "expand", "finish"]))
        maps = run["state"]["research"]["overviews"]
        self.assertEqual([entry["stage"] for entry in maps], ["intermediate", "final"])
        self.assertIn("phase shift 571", encode(self.inputs(run, "generate")[-1]))
        self.assertEqual(run["status"]["status"], "complete")

    def test_history_finds_early_reviews_and_debates_even_after_seven_matches(self):
        class Long(Scripted):
            def reply(self, packet):
                result = super().reply(packet)
                if packet["action"] == "opening" and not hasattr(self, "opening_marked"):
                    result["A"] = "early calibration signal"
                    self.opening_marked = True
                if packet["action"] == "review" and not hasattr(self, "marked"):
                    result.update(objection="first concern never resolved", severity="major")
                    self.marked = True
                if packet["action"] == "decide" and result["choice"] == "expand":
                    result.update(focus="new explanation " + str(packet["inputs"]["progress"]["games"]))
                return result
        self.start(budget=110)
        snap = self.play(Long(["recheck/H000001"] + ["expand"] * 6 + ["finish"]))
        data = self.inputs(snap, "feedback")[-1]
        self.assertGreaterEqual(data["progress"]["games"], 7)
        self.assertIn("early calibration signal", encode(data))
        self.assertIn("first concern never resolved", encode(data))
        self.assertGreaterEqual(data["memory"]["counts"]["review"], 9)
        self.assertEqual(data["memory"]["counts"]["match"], 7)
        self.assertNotIn("memory", self.inputs(snap, "vote")[-1])

    def test_history_compaction_exposes_omissions_and_exact_lookup(self):
        from memory import recall
        self.start()
        snap = self.play(Marked(["leader", "finish"]))
        short = recall(snap["state"], query="phase shift 571", budget=900)
        self.assertGreater(short["omitted"], 0)
        first = short["records"][0]
        self.assertEqual(first["kind"], "overview")
        exact = recall(snap["state"], record=first["id"])
        self.assertEqual(len(exact["records"]), 1)
        self.assertIn("phase shift 571", encode(exact))
        self.assertEqual(exact["records"][0]["body"]["result"]["limitations"], "boundary n=3")

    def test_supervisor_can_retrieve_a_named_debate_before_acting(self):
        class Lookup(Scripted):
            def reply(self, packet):
                result = super().reply(packet)
                if result.get("choice") == "recall":
                    result["focus"] = "R1/match/M0001"
                return result
        self.start()
        snap = self.play(Lookup(["recall", "finish"]))
        after = self.inputs(snap, "decide")[-1]["requested_records"]["records"]
        self.assertEqual(len(after), 1)
        self.assertEqual(after[0]["id"], "R1/match/M0001")
        self.assertIn("reply", after[0]["body"])
        self.assertEqual(set(after[0]["body"]["votes"]), {"ab", "ba"})

    def test_self_reported_use_is_separate_from_delivery_and_cross_checked(self):
        self.start()
        run = self.play(Marked(["survey", "expand", "finish"]))
        info = audit(run)
        self.assertGreater(info["overview_dispatches"]["generation"], 0)
        self.assertGreater(info["reported_use"]["applied"], 0)
        self.assertIn("研究任务自报", report(run))
        intro = next(c for c in run["calls"] if c["packet"]["action"] == "overview")
        generation = [c for c in run["calls"] if c["packet"]["action"] == "generate"][-1]
        self.assertEqual(generation["packet"]["inputs"]["overview"]["job"], intro["job"])
        self.assertLess(intro["ended"], generation["started"])
        self.assertNotIn("uptake", encode(self.inputs(run, "vote")))
        run["state"]["research"]["overviews"][0]["result"]["next_test"] = "tamper"
        with self.assertRaisesRegex(ValueError, "overview"):
            audit(run)

    def test_an_existing_solution_in_the_plan_cannot_be_counted_as_a_discovery(self):
        class Echo(Scripted):
            def reply(self, packet):
                result = super().reply(packet)
                if packet["action"] == "plan":
                    result["routes"].append(dict(focus="child1 mechanism", methods=["expansion"]))
                if packet["action"] == "review":
                    result["contribution"] = dict(kind="new_mechanism", source="none",
                                                  reason="claims priority", discriminator="different")
                return result
        self.start()
        snap = self.play(Echo(["leader", "finish"]))
        attribution = audit(snap)["revisions"][-1]["contributions"]["H000003"]
        self.assertEqual(attribution["kind"], "elaboration")
        self.assertEqual(attribution["source"], "plan/3")
        self.assertNotIn("contribution", encode(self.inputs(snap, "vote")))
        self.assertIn("plan/3", report(snap))

    def test_parameter_change_and_rewording_are_distinct_from_new_mechanisms(self):
        class Numerical(Scripted):
            def reply(self, packet):
                result = super().reply(packet)
                if packet["action"] == "generate" and result["title"] == "fast":
                    result["mechanism"] = "cap at 3"
                if packet["action"] == "evolve":
                    result["mechanism"] = "cap at 4"
                return result
        self.start()
        snap = self.play(Numerical(["leader", "finish"]))
        change = audit(snap)["revisions"][-1]["contributions"]["H000003"]
        self.assertEqual(change["kind"], "parameter")
        self.start()
        snap = self.play(Scripted(relation="duplicate"))
        self.assertEqual(audit(snap)["revisions"][-1]["contributions"]["H000002"]["kind"], "wording")

    def test_formal_review_reaches_reevaluation_without_changing_original_votes(self):
        self.start()
        first = self.play(Scripted())
        review = dict(target="H000001", reviewer="reviewer-seven", expertise="calibration",
                      conflict="shared equipment", recommendation="revise", comment="meter changes phase",
                      change_if="counterbalanced phases",
                      evidence=[dict(source="s", quote="读数", support="uncontrolled")])
        with transaction(self.folder) as tx:
            self.flow.change(tx, {"review": review})
        after = self.play(Scripted())
        state = after["state"]
        self.assertEqual(state["history"][0]["research"]["matches"], first["state"]["research"]["matches"])
        self.assertEqual(state["revision"], 2)
        self.assertIn("meter changes phase", encode(self.inputs(after, "review")[2:]))
        self.assertIn("shared equipment", report(after))
        self.assertNotIn("reviewer-seven", encode(self.inputs(after, "vote")))
        self.assertIn("meter changes phase", encode(self.inputs(after, "overview")[-1]))
        with self.assertRaises(ValueError), transaction(self.folder) as tx:
            self.flow.change(tx, {"review": dict(review, target="H888888")})

    def test_withdrawal_survives_new_evidence_and_restoration_requires_review(self):
        self.start(budget=100)
        self.play(Scripted())
        for update in ({"withdraw": {"target": "H000001", "reason": "measurement changed"}},
                       {"sources": {"more": "another result"}}):
            with transaction(self.folder) as tx:
                self.flow.change(tx, update)
            after = self.play(Scripted())
            self.assertNotIn("H000001", after["samples"][-1]["eligible"])
            self.assertIn("measurement changed", report(after))
        with transaction(self.folder) as tx:
            self.flow.change(tx, {"restore": {"target": "H000001", "reason": "new calibration"}})
        again = self.play(Scripted())
        self.assertIn("H000001", again["samples"][-1]["eligible"])
        self.assertTrue(again["state"]["research"]["reviews"]["H000001"])

    def test_expert_recommendations_have_specific_tasks_and_cannot_invent_names(self):
        self.start()
        result = self.play(Scripted())
        self.assertIn("计量", report(result))
        self.assertIn("conflicting affiliations", report(result))

        class Fabricated(Scripted):
            def reply(self, packet):
                result = super().reply(packet)
                if packet["action"] == "overview":
                    result["experts"][0].update(person="unknown person", source="s")
                return result
        self.start()
        result = self.play(Fabricated(), check=False)
        self.assertEqual(result["status"]["status"], "needs_resolution")

    def test_withdrawal_direction_reaches_followup_and_is_not_counted_again_in_later_revisions(self):
        from memory import recall
        self.start(budget=90)
        self.play(Scripted())
        reason = "the reference clock drifted"
        with transaction(self.folder) as tx:
            self.flow.change(tx, {"withdraw": {"target": "H000001", "reason": reason}})
        later = self.play(Scripted(["expand"]))
        self.assertEqual(self.inputs(later, "generate")[-1]["withdrawn"]["H000001"]["reason"], reason)
        with transaction(self.folder) as tx:
            self.flow.change(tx, {"note": "Use the new reference in future measurements"})
        last = self.play(Scripted())
        actions = recall(last["state"], kinds={"intervention"})
        self.assertEqual(actions["total"], 1)
        self.assertEqual(actions["records"][0]["revision"], 2)
        self.assertEqual(actions["records"][0]["body"]["reason"], reason)
        self.assertIn(reason, encode(self.inputs(last, "plan")[-1]))
        self.assertNotIn(reason, encode(self.inputs(last, "vote")))

    def test_earlier_review_alternatives_and_researcher_ideas_are_not_new_discoveries(self):
        class Prior(Scripted):
            def reply(self, packet):
                result = super().reply(packet)
                if packet["action"] == "review" and packet["inputs"]["proposal"]["title"] == "fast":
                    result["alternative"] = "try the child1 mechanism first"
                if packet["action"] == "generate" and "external clue" in packet["inputs"]["route"]:
                    result.update(idea("buffer"))
                    result["mechanism"] = "latency at the buffer"
                return result

        self.start(budget=60)
        first = self.play(Prior(["leader"]))
        credit = audit(first)["revisions"][0]["contributions"]["H000003"]
        self.assertEqual(credit["kind"], "elaboration")
        self.assertTrue(credit["source"].startswith("review/"), credit)
        with transaction(self.folder) as tx:
            self.flow.change(tx, {"idea": "external clue: latency at the buffer"})
        second = self.play(Prior())
        credit = audit(second)["revisions"][0]["contributions"]["H000004"]
        self.assertEqual(credit["kind"], "elaboration")
        self.assertTrue(credit["source"].startswith("scientist_idea/"), credit)
        self.assertNotIn("external clue", encode(self.inputs(second, "vote")))

    def test_changed_evidence_delivers_the_old_limit_as_history_without_carrying_its_votes(self):
        for control in (None, "meta-review"):
            self.start(budget=70, ablate=control)
            first = self.play(Marked())
            with transaction(self.folder) as tx:
                self.flow.change(tx, {"criterion": "hold out a new phase",
                                      "sources": {"cal": "new phase data"}})
            later = self.play(Marked())
            following = later["calls"][len(first["calls"]):]
            proposals = [c for c in following if c["packet"]["action"] == "generate"]
            self.assertEqual(len(proposals), 2)
            for call in proposals:
                inputs = call["packet"]["inputs"]
                if control:
                    self.assertNotIn("phase shift 571", encode(inputs))
                    self.assertNotIn("prior_overview", inputs)
                    continue
                past = inputs["prior_overview"]
                self.assertEqual(past["revision"], 1)
                self.assertEqual(past["criterion"], STUDY["criterion"])
                self.assertEqual(past["result"]["next_test"], "phase shift 571")
                self.assertNotIn("votes", past)
                self.assertIn("uptake", call["result"])
                self.assertEqual(inputs["study"]["criterion"], "hold out a new phase")
                self.assertEqual(set(inputs["prior"]), {"H000001", "H000002"})
            for c in following:
                if c["packet"]["action"] == "vote":
                    self.assertNotIn("phase shift 571", encode(c["packet"]["inputs"]))
            count = audit(later)["historical_overview_dispatches"]
            self.assertEqual(count.get("generation", 0), 0 if control else 2)

    def test_new_directions_follow_the_revised_plan_and_its_required_search(self):
        class Replan(Scripted):
            def reply(self, packet):
                answer = super().reply(packet)
                if packet["action"] == "plan":
                    answer.update(constraints="new material limits", queries=["new reading"])
                return answer

        self.start(budget=65, workers=4)
        first = self.play(Scripted())
        with transaction(self.folder) as tx:
            self.flow.change(tx, {"note": "check the new reading", "idea": "alternate clock"})
        more = self.play(Replan())
        calls = more["calls"][len(first["calls"]):]
        self.assertEqual([c["packet"]["action"] for c in calls[:2]], ["plan", "discover"])
        attempts = [c for c in calls if c["packet"]["action"] == "generate"
                    and c["packet"]["inputs"]["route"] == "alternate clock"]
        self.assertEqual(len(attempts), 1)
        self.assertGreaterEqual(attempts[0]["started"], calls[1]["ended"])
        self.assertEqual(attempts[0]["packet"]["inputs"]["plan"]["constraints"], "new material limits")

    def test_held_suggestion_is_preserved_and_cannot_run_before_new_authorization(self):
        class Pause(Scripted):
            def reply(self, packet):
                result = super().reply(packet)
                if packet["action"] == "plan":
                    result.update(safety="hold", risks=["need to clarify scope"])
                return result

        self.start(workers=2)
        with transaction(self.folder) as tx:
            self.flow.change(tx, {"idea": "delayed measurement"})
        held = self.play(Pause())
        self.assertEqual(held["status"]["status"], "needs_review")
        self.assertEqual([c["packet"]["action"] for c in held["calls"]], ["plan"])
        with transaction(self.folder) as tx:
            self.flow.change(tx, {"note": "analyze only the example in the study"})
        result = self.play(Scripted())
        self.assertEqual([p["route"] for p in self.inputs(result, "generate")].count("delayed measurement"), 1)
        self.assertEqual(result["state"]["research"]["pending_ideas"], [])

    def test_candidate_submitted_in_the_middle_of_initial_retrieval_waits_for_material(self):
        class NewSources(Scripted):
            def reply(self, packet):
                result = super().reply(packet)
                if packet["action"] == "plan":
                    result["queries"] = ["new data"]
                if packet["action"] == "decide" and packet["inputs"]["allocation"]["concurrent"]:
                    result["choice"] = "wait"
                return result

        self.start(workers=4)
        self.play(NewSources(), 1)
        with transaction(self.folder) as tx:
            self.flow.change(tx, {"candidate": idea("delayed")})
            first = tx.claim(self.flow, "search")
            self.assertEqual(first["packet"]["action"], "discover")
            self.assertIsNone(tx.claim(self.flow, "reviewer"))
            tx.complete(self.flow, first["ticket"], NewSources().reply(first["packet"]))
        run = self.play(NewSources())
        checks = [row for row in self.inputs(run, "review") if row["proposal"]["title"] == "delayed"]
        self.assertEqual(len(checks), 1)
        self.assertEqual(checks[0]["study"]["searches"][0]["status"], "empty")

    def test_the_same_latest_review_does_not_crowd_out_earlier_records(self):
        class Detailed(Scripted):
            def reply(self, packet):
                result = super().reply(packet)
                if packet["action"] in ("review", "recheck"):
                    result["objection"] = packet["action"] + "-" + str(len(self.packets)) + "批次偏差" * 880
                return result

        self.start()
        run = self.play(Detailed(["recheck/H000001", "recheck/H000002"] * 2))
        inputs = self.inputs(run, "overview")[-1]
        memory = inputs["memory"]
        self.assertEqual(memory["counts"]["review"], 6)
        self.assertEqual(memory["omitted"], 0)
        self.assertEqual(memory["shortened"], 0)
        for key, rows in run["state"]["research"]["reviews"].items():
            refs = [row for row in memory["records"] if row["kind"] == "review" and key in row["targets"]]
            self.assertEqual(len(refs), len(rows))
            for item in rows:
                self.assertEqual(encode(inputs).count(item["result"]["objection"]), 1)
            ref = next(row["body"] for row in refs if row["body"]["job"] == rows[-1]["job"])
            self.assertEqual(ref["result"], {"see": "reviews", "target": key})
            self.assertEqual(inputs["reviews"][key], rows[-1]["result"])

    def test_overflow_keeps_traceable_objection_cues_and_says_how_many_are_missing(self):
        from memory import recall
        self.start()
        snap = self.play(Scripted(["recheck/H000001"] * 4))
        state = snap["state"]
        for i, row in enumerate(state["research"]["reviews"]["H000001"]):
            row["result"].update(objection=f"premise {i} is sensitive to temperature. " + "测量" * 3500,
                                 severity="major")
        data = recall(state, kinds={"review"}, budget=3600)
        self.assertGreater(data["omitted"], 0)
        self.assertGreater(data["shortened"], 0)
        index = data["index"]
        self.assertTrue(index)
        self.assertEqual(len(index) + data["unindexed"], data["omitted"] + data["shortened"])
        self.assertTrue(any("sensitive to temperature" in row["cue"] for row in index))
        for row in index:
            original = recall(state, record=row["id"])["records"][0]
            self.assertEqual(original["id"], row["id"])
            self.assertIn(row["cue"], original["body"]["result"]["objection"])
            self.assertLessEqual(len(row["cue"]), 120)
        self.assertLess(len(encode(index)), 700)

    def test_brief_distinguishes_changed_eligibility_from_scientific_confirmation(self):
        self.start(budget=60)
        self.play(Marked())
        with transaction(self.folder) as tx:
            self.flow.change(tx, {"withdraw": {"target": "H000001", "reason": "input clock changed"}})
        pending = self.play(Scripted(), until=14)
        draft = report(pending, brief=True)
        self.assertIn("本版尚无最终综述", draft)
        self.assertIn("旧版判断", draft)
        self.assertNotIn("## 当前判断", draft)
        current = self.play(Scripted())
        text = report(current, brief=True)
        self.assertIn("## 当前判断", text)
        self.assertIn("H000001", text)
        self.assertIn("input clock changed", text)
        self.assertIn("失去比较资格", text)
        self.assertIn("下一项检验", text)
        self.assertNotIn("## 候选与反例", text)
        self.assertNotIn("## 反馈与综述的使用", text)
        self.assertLess(len(text), len(report(current)))
