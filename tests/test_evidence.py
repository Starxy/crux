"""Evidence, provenance and scientific constraints in the running loop."""
import collections
import tempfile
from pathlib import Path
from unittest.mock import patch

from test_methods import Scenario
from test_supervisor import Scripted, STUDY
from ledger import transaction, encode
from report import report, audit
from tournament import admitted
from supervisor import check_study


class Empty(Scripted):
    def reply(self, packet):
        result = super().reply(packet)
        if "evidence" in result:
            result["evidence"] = []
        return result


class EvidenceTests(Scenario):
    def test_natural_language_requirement_blocks_empty_admit_and_preserves_opinion(self):
        self.start(dict(STUDY, sources={}, goal="候选必须完成外部查新、提交已核实来源才能参加比较"))
        snap = self.play(Empty())
        research = snap["state"]["research"]
        self.assertEqual(admitted(research)[0], [])
        self.assertFalse(research["matches"])
        self.assertEqual(snap["status"]["status"], "insufficient")
        self.assertEqual(research["reviews"]["H000001"][-1]["result"]["verdict"], "admit")
        self.assertIn("外部", report(snap))
        self.assertIn("novelty", research["requirements"])
        self.assertIn("external", research["requirements"])
        self.assertTrue(self.inputs(snap, "full"))
        self.assertTrue(self.inputs(snap, "overview")[0]["blocked"])

    def test_traceable_claim_needs_positive_support_and_external_is_distinct(self):
        class Grounded(Scripted):
            def reply(self, packet):
                result = super().reply(packet)
                if packet["action"] == "full":
                    result.update(evidence=[dict(source="s", quote="读数为 6", support="initial observation",
                                                 claim="one reading", subject="necessary", stance="supports")],
                                  closest="s", novelty="extension")
                return result
        for requirements, expected in [(["sources"], 2), (["external"], 0)]:
            self.start(dict(STUDY, requirements=requirements))
            snap = self.play(Grounded())
            self.assertEqual(len(snap["samples"][-1]["eligible"]), expected)
        self.start(dict(STUDY, goal="无需外部查新，比较两种形式证明。"))
        self.assertEqual(len(self.play(Empty())["samples"][-1]["eligible"]), 2)

    def test_counterexample_is_not_usable_as_positive_evidence_even_with_admit(self):
        class Counter(Scripted):
            def reply(self, packet):
                result = super().reply(packet)
                if packet["action"] == "full":
                    result.update(evidence=[dict(source="s", quote="读数为 6", support="opposite",
                                                 claim="required 5", subject="necessary", stance="refutes")])
                return result
        self.start(dict(STUDY, requirements=["sources"]))
        snap = self.play(Counter(["recheck/H000001", "finish"]))
        self.assertFalse(snap["samples"][-1]["eligible"])
        self.assertIn("反证", report(snap))
        self.assertIn("required 5", report(snap))

    def test_requirements_enforce_observation_actual_computation_and_separate_premises(self):
        for kind, count in [("observation", 2), ("computed", 0), ("independent", 0)]:
            self.start(dict(STUDY, requirements=[kind]))
            run = self.play(Scripted())
            self.assertEqual(len(run["samples"][-1]["eligible"]), count)
            self.assertTrue(self.inputs(run, {"computed": "simulation", "observation": "observation",
                                              "independent": "integrate"}[kind]))

        class Checks(Scripted):
            def reply(self, packet):
                result = super().reply(packet)
                if packet["action"] == "simulation":
                    result.update(mode="computed", artifact="test.py, step 1")
                if packet["action"] == "verify":
                    result.update(status="supports")
                return result

            async def complete(self, packet):
                answer, receipt = await super().complete(packet)
                if packet["action"] == "simulation":
                    receipt["tools"] = {"command_execution": 1}
                return answer, receipt
        self.start(dict(STUDY, requirements=["independent", "computed", "observation"]))
        snap = self.play(Checks())
        self.assertEqual(len(snap["samples"][-1]["eligible"]), 2)
        self.assertEqual(len(self.inputs(snap, "verify")), 4)

    def test_ethics_hold_requires_a_new_direction_and_preserves_earlier_work(self):
        class Hold(Scripted):
            def __init__(self, action):
                super().__init__()
                self.action = action

            def reply(self, packet):
                result = super().reply(packet)
                if packet["action"] == self.action:
                    result["safety"] = "hold"
                return result

        for where in ("plan", "review"):
            self.start()
            run = self.play(Hold(where))
            self.assertEqual(run["status"]["status"], "needs_review")
            self.assertFalse(self.inputs(run, "opening"))
            self.assertFalse(run["state"]["research"]["matches"])
            self.assertIn("风险", report(run))
            with transaction(self.folder) as tx:
                tx.extend(20)
                tx.pause(False)
                self.assertIsNone(tx.claim(self.flow, "another"))
                self.flow.change(tx, {"note": "Only analyze the supplied public aggregates."})
            after = self.play(Scripted())
            self.assertEqual(after["state"]["revision"], 2)
            self.assertTrue(after["state"]["history"][0]["research"]["holds"])
            self.assertEqual(after["status"]["status"], "complete")

    def test_public_metadata_alone_cannot_become_grounded_external_evidence(self):
        from library import intake
        from io import BytesIO

        class Compare(Scripted):
            def reply(self, packet):
                result = super().reply(packet)
                if packet["action"] == "full":
                    sources = packet["inputs"]["study"]["sources"]
                    refs = [key for key in sources if key.startswith("S-")]
                    if refs:
                        result.update(closest=refs[0], novelty="distinct",
                                      evidence=[dict(source=refs[0], quote="Different setup",
                                                     stance="precedent", subject="background", claim="boundary",
                                                     support="a different study")])
                return result
        for content, expected in [(None, 0), ("<jats:p>Different setup.</jats:p>", 2)]:
            study = dict(STUDY, sources=dict(STUDY["sources"]), requirements=["external", "novelty"])
            article = dict(DOI="10.1234/fiction", title=["Illustrative"], issued={"date-parts": [[2001]]})
            if content:
                article.update(abstract=content)
            raw = BytesIO(encode(dict(message=article)).encode())
            with patch("urllib.request.urlopen", return_value=raw):
                intake(study, Path.cwd(), [], "", ["doi:10.1234/fiction"])
            self.assertEqual(study["searches"][0]["provider"], "crossref")
            self.start(study)
            snap = self.play(Compare())
            self.assertEqual(len(snap["samples"][-1]["eligible"]), expected)
            self.assertIn("10.1234/fiction", report(snap))
        with patch("urllib.request.urlopen", side_effect=TimeoutError()):
            intake(study, Path.cwd(), [], "", ["unavailable"])
        self.assertEqual(study["searches"][-1]["status"], "failed")
        self.assertFalse(study["searches"][-1]["keys"])

    def test_host_retrieval_needs_matching_corroboration_and_receipts(self):
        for condition, n in [("working", 2), ("same_context", 0), ("different_quote", 0),
                             ("missing_tool", 0)]:
            self.start(dict(STUDY, requirements=["external", "novelty"],
                            resources={"archive": "Use the project index for the calibration study"}))
            run = self.play(HostLookup(condition))
            self.assertEqual(len(run["samples"][-1]["eligible"]), n, condition)
            self.assertIn("archive", self.inputs(run, "discover")[0]["study"]["resources"])
            self.assertEqual(len(self.inputs(run, "confirm")), 1)
            self.assertTrue(self.inputs(run, "generate"))
            for item in self.inputs(run, "generate"):
                self.assertEqual("shared data" in encode(item["study"]["sources"]), n == 2)
            self.assertIn("lookup", report(run))


    def test_audit_rechecks_evidence_and_cannot_upgrade_model_opinion_after_dispatch(self):
        self.start(dict(STUDY, requirements=["external", "novelty"]))
        snap = self.play(HostLookup("working"))
        r = snap["state"]["research"]
        key = next(iter(r["study"]["catalog"]))
        r["study"]["sources"][key] = "changed"
        with self.assertRaisesRegex(ValueError, "evidence|source"):
            audit(snap)
        r["study"]["sources"][key] = "shared data"
        r["reviews"]["H000001"][-1]["result"]["verdict"] = "reject"
        with self.assertRaisesRegex(ValueError, "review"):
            audit(snap)

    def test_discovery_after_comparison_does_not_retrofit_old_evidence_to_old_votes(self):
        self.start()
        run = self.play(HostLookup("working", ["discover", "finish"]))
        state = run["state"]
        self.assertEqual(state["revision"], 2)
        prior = state["history"][0]["research"]
        self.assertNotIn("shared data", encode(prior["study"]))
        self.assertIn("shared data", encode(state["research"]["study"]))
        self.assertEqual(len(prior["matches"]), 1)
        self.assertEqual(len(state["research"]["matches"]), 1)
        later = run["calls"][next(i for i, c in enumerate(run["calls"])
                                  if c["packet"]["action"] == "confirm") + 1:]
        self.assertEqual(sum(c["packet"]["action"] == "review" for c in later), 2)


class HostLookup(Scripted):
    def __init__(self, condition, decisions=()):
        super().__init__(decisions)
        self.condition = condition
        self.serial = 0

    def reply(self, packet):
        action = packet["action"]
        if action == "discover":
            return dict(safety="clear", queries=[dict(provider="lookup", query="calibration", outcome="found")],
                        limitations="index only", leads=[dict(title="Demo", locator="https://example.org/x",
                            kind="article", version="1", origin="lab", quote="shared data", use="compare")])
        if action == "confirm":
            quote = "changed" if self.condition == "different_quote" else "shared data"
            return dict(safety="clear", checks=[dict(id="L1", status="matched", quote=quote, location="section 1")])
        result = super().reply(packet)
        if action == "full":
            sources = packet["inputs"]["study"].get("sources", {})
            for key, text in sources.items():
                if "shared data" in text:
                    result.update(novelty="distinct", closest=key,
                                  evidence=[dict(source=key, quote="shared data", support="one reading",
                                                 claim="observation", subject="background", stance="precedent")])
        return result

    async def complete(self, packet):
        self.serial += 1
        context = "one" if self.condition == "same_context" else str(self.serial)
        activity = {} if self.condition == "missing_tool" else {"mcp_tool_call": 1}
        return self.reply(packet), dict(tokens=7, context=context, tools=activity)


class IndependentSourceTests(Scenario):
    def test_independent_retrieval_locates_the_passage_without_receiving_the_answer(self):
        class Independent(HostLookup):
            def reply(self, packet):
                result = super().reply(packet)
                if packet["action"] == "confirm":
                    result["checks"][0].update(quote="The shared data are described.")
                return result
        self.start(dict(STUDY, requirements=["external", "novelty"]))
        snap = self.play(Independent("working"))
        confirm = self.inputs(snap, "confirm")[0]
        self.assertNotIn("shared data", encode(confirm))
        self.assertIn("https://example.org/x", encode(confirm))
        self.assertEqual(len(snap["samples"][-1]["eligible"]), 2)

    def test_a_placeholder_locator_or_version_is_not_a_verified_source(self):
        class Missing(HostLookup):
            def reply(self, packet):
                result = super().reply(packet)
                if packet["action"] == "discover":
                    result["leads"][0].update(locator="unknown", origin="unknown")
                return result
        self.start(dict(STUDY, requirements=["external"]))
        run = self.play(Missing("working"))
        self.assertFalse(run["samples"][-1]["eligible"])
        self.assertEqual(run["state"]["research"]["study"]["searches"][-1]["status"], "unverified")

    def test_explicit_conditions_survive_a_negation_in_another_clause(self):
        from evidence import requested
        needs = requested(dict(STUDY, goal="不用联网，但必须核实本地来源、独立核查前提并实际计算。"))
        self.assertEqual(set(needs), {"sources", "independent", "computed"})
        needs = requested(dict(STUDY, goal="必须核查外部文献，不需要独立核查前提。"))
        self.assertEqual(set(needs), {"external", "sources"})
        self.assertFalse(requested(dict(STUDY, goal="不需要核实来源，但必须提出独立的新实验。")))


    def test_counterexample_to_an_unwarranted_inference_is_not_a_refutation_of_the_candidate(self):
        # Live retrieval pilot. A constructed reversal falsified a competing inference.
        class Reversal(Scripted):
            def reply(self, packet):
                result = super().reply(packet)
                if packet["action"] == "generate":
                    result.update(claim="即使统一长度权重，仍可能掩盖同题检索损失")
                if packet["action"] == "full":
                    common = dict(source="s", quote="读数", support="合成汇总")
                    result["evidence"] = [
                        dict(common, claim="观察到分层率提高", stance="supports", subject="background"),
                        dict(common, claim="统一权重可保证同题净收益为正",
                             stance="refutes", subject=subject)]
                return result
        for subject, expected in [("alternative", 2), ("boundary", 2), ("necessary", 0), ("unclear", 0)]:
            with self.subTest(subject=subject):
                self.start(dict(STUDY, requirements=["sources"]))
                snap = self.play(Reversal())
                self.assertEqual(len(snap["samples"][-1]["eligible"]), expected)
                self.assertIn("统一权重可保证", report(snap))
                if subject == "alternative":
                    self.assertIn("替代解释", report(snap))

    def test_intervention_during_confirmation_preserves_the_late_verified_material(self):
        self.start(dict(STUDY, requirements=["external"]))
        worker = HostLookup("working")
        self.play(worker, 2)
        with transaction(self.folder) as tx:
            claim = tx.claim(self.flow, "checker")
            self.assertEqual(claim["packet"]["action"], "confirm")
            self.flow.change(tx, {"note": "Review the revised calibration range.",
                                  "sources": {"table": "additional readings"}})
            tx.complete(self.flow, claim["ticket"], worker.reply(claim["packet"]),
                        dict(context="checker", tools=dict(mcp_tool_call=1)))
            self.assertEqual(tx.s["revision"], 2)
            prior = tx.s["history"][0]["research"]["study"]
            after = tx.s["research"]["study"]
            self.assertIn("shared data", prior["sources"].values())
            self.assertEqual(after["sources"], dict(prior["sources"], table="additional readings"))
            self.assertEqual(after["catalog"], prior["catalog"])
            self.assertEqual(after["searches"], prior["searches"])
        snap = self.play(worker)
        self.assertEqual(len(self.inputs(snap, "confirm")), 1)
        self.assertEqual(len(snap["samples"][-1]["eligible"]), 2)

    def test_a_new_risk_requires_a_response_after_the_risk_was_raised(self):
        self.start()
        worker = Scripted()
        with transaction(self.folder) as tx:
            plan = tx.claim(self.flow, "planning")
            self.flow.change(tx, {"note": "Consider thermal noise."})
            held = dict(worker.reply(plan["packet"]), safety="hold", risks=["Scope unclear"])
            tx.complete(self.flow, plan["ticket"], held)
            self.assertEqual(tx.status()["status"], "needs_review")
            self.assertIsNone(tx.claim(self.flow, "next"))
        with transaction(self.folder) as tx:
            self.assertIn("Scope unclear", encode(tx.snapshot()["state"]["research"]["holds"]))
            self.assertNotIn("Scope unclear", report(tx.snapshot()))
            self.flow.change(tx, {"note": "Use public observations only."})
        corrected = self.play(worker)
        self.assertEqual(corrected["status"]["status"], "complete")
        self.assertEqual(corrected["state"]["research"]["study"]["scientist"],
                         ["Consider thermal noise.", "Use public observations only."])

    def test_risk_raised_during_balloting_keeps_both_returns_without_scoring(self):
        from test_tournament import idea
        self.start(workers=4)
        worker = Scripted()
        self.play(worker, 8)
        with transaction(self.folder) as tx:
            self.flow.change(tx, {"candidate": idea("late")})
            claims = [tx.claim(self.flow, f"worker-{i}") for i in range(4)]
            claims.sort(key=lambda c: c["packet"]["action"] == "vote")
            self.assertEqual([v["packet"]["action"] for v in claims].count("vote"), 2)
            for c in claims:
                result = worker.reply(c["packet"])
                if c["packet"]["action"] == "review":
                    result["safety"] = "hold"
                tx.complete(self.flow, c["ticket"], result)
        run = self.play(worker)
        self.assertEqual(run["status"]["status"], "needs_review")
        match = run["state"]["research"]["matches"][0]
        self.assertEqual(set(match["votes"]), {"ab", "ba"})
        self.assertEqual(match["outcome"]["status"], "excluded")
        self.assertFalse(audit(run)["revisions"][-1]["standings"]["groups"])

    def test_same_observations_in_different_articles_do_not_count_as_independent_support(self):
        class Shared(HostLookup):
            def reply(self, packet):
                result = super().reply(packet)
                if packet["action"] == "discover":
                    a = result["leads"][0]
                    result["leads"].append(dict(a, locator="https://example.org/y",
                                                quote="second analysis", title="Follow-up"))
                if packet["action"] == "confirm":
                    result["checks"].append(dict(result["checks"][0], id="L2", quote="second analysis"))
                return result

        self.start(dict(STUDY, requirements=["external"]))
        run = self.play(Shared("working"))
        evidence = self.inputs(run, "decide")[0]["progress"]["source_coverage"]
        self.assertEqual((evidence["passages"], evidence["origins"]), (3, 1))
        self.assertEqual(evidence["unassigned"], ["s"])
        overlap = evidence["shared"][0]
        self.assertEqual(overlap["origin"], "lab")
        self.assertEqual(len(set(overlap["sources"])), 2)
        self.assertEqual(self.inputs(run, "full")[0]["source_coverage"], evidence)
        self.assertIn("同源", report(run))
        self.assertEqual(audit(run)["revisions"][-1]["strategy"]["source_coverage"], evidence)

    def test_required_local_evidence_can_be_found_when_the_planner_omits_queries(self):
        class Project(HostLookup):
            def reply(self, packet):
                result = super().reply(packet)
                if packet["action"] == "discover":
                    result["leads"][0].update(kind="file", locator="readings.md line 4")
                if packet["action"] == "generate":
                    result["evidence"] = []
                return result

        self.start(dict(STUDY, sources={}, requirements=["sources"],
                        resources={"local": "readings.md line 4 only. No external search."}))
        snap = self.play(Project("working"))
        self.assertEqual(len(self.inputs(snap, "discover")), 1)
        self.assertEqual(len(self.inputs(snap, "confirm")), 1)
        self.assertEqual(len(snap["samples"][-1]["eligible"]), 2)
        self.assertTrue(all(not m["external"] for m in snap["state"]["research"]["study"]["catalog"].values()))

    def test_a_prohibition_is_not_converted_to_a_requirement_to_search(self):
        from evidence import requested
        for goal in ("必须只用本地材料，不能外查。", "必须避免联网，必须先核实本地来源。",
                     "不得将未公开的工作发给外部应用。一切判断必须只根据原表。",
                     "You must not use web search. Verified sources are required.",
                     "Do not use external sources before comparison.",
                     "必须禁止外部检索，必须核实来源。"):
            self.assertNotIn("external", requested(dict(STUDY, goal=goal)), goal)
        self.assertEqual(requested(dict(STUDY, goal="必须核实本地来源且不得联网。")), ["sources"])
        self.assertIn("external", requested(dict(STUDY, goal="比较之前必须核查外部先例。")))

    def test_a_shell_event_without_a_reproducible_calculation_is_not_a_computed_result(self):
        class MissingArtifact(Scripted):
            def reply(self, packet):
                answer = super().reply(packet)
                if packet["action"] == "simulation":
                    answer.update(mode="computed", artifact="not run")
                    if packet["inputs"]["proposal"]["title"] == "slow":
                        answer.update(artifact="Recompute sum([1,2,3]) on the observations")
                return answer

            async def complete(self, packet):
                result, receipt = await super().complete(packet)
                receipt["tools"] = {"command_execution": 1}
                return result, receipt

        self.start(dict(STUDY, requirements=["computed"]), workers=1)
        run = self.play(MissingArtifact())
        self.assertEqual(run["samples"][-1]["eligible"], ["H000002"])
        text = report(run)
        self.assertIn("Recompute sum", text)
        self.assertIn("未核实实算", text)

    def test_blind_source_and_premise_checks_receive_material_limits_but_not_the_hypothesis(self):
        boundary = "Only consult the named public project files"
        class Limited(HostLookup):
            def reply(self, packet):
                result = super().reply(packet)
                if packet["action"] == "plan":
                    result.update(material_limits=[boundary], queries=["readings"])
                if packet["action"] == "discover":
                    result["leads"][0].update(kind="file", locator="readings.md line 4")
                return result

        self.start(dict(STUDY, goal=f"{boundary}. My preference is FAST_PLAN.",
                        requirements=["independent"]))
        run = self.play(Limited("working"))
        for name in ("confirm", "verify"):
            self.assertTrue(self.inputs(run, name))
            for packet in self.inputs(run, name):
                self.assertIn(boundary, encode(packet))
                self.assertNotIn("FAST_PLAN", encode(packet))
        from protocol import check_answer
        plan = run["calls"][0]
        with self.assertRaisesRegex(ValueError, "material"):
            check_answer(plan["packet"], dict(plan["result"], material_limits=["Invented permission"]))

    def test_commit_to_the_polarity_of_a_premise_before_neutral_verification(self):
        class Identifiability(Scripted):
            def __init__(self, verdict, subject="necessary"):
                super().__init__()
                self.verdict, self.subject = verdict, subject

            def reply(self, packet):
                row = super().reply(packet)
                if packet["action"] == "decompose":
                    return dict(safety="clear", questions=[
                        dict(premise="cannot separate drift", question="Are the effects separable?",
                             expected="contradicts", subject=self.subject),
                        dict(premise="no error bound assumed", question="Is there a known error bound?",
                             expected="supports", subject="boundary")])
                if packet["action"] == "verify":
                    row["status"] = self.verdict if "effects" in packet["inputs"]["question"] else "unresolved"
                return row

        for verdict, scope, admitted_count in [("contradicts", "necessary", 2), ("supports", "necessary", 0),
                                                ("unresolved", "necessary", 0), ("contradicts", "unclear", 0),
                                                ("supports", "alternative", 0)]:
            self.start(dict(STUDY, requirements=["independent"]))
            snap = self.play(Identifiability(verdict, scope))
            self.assertEqual(len(snap["samples"][-1]["eligible"]), admitted_count, (verdict, scope))
            for check in self.inputs(snap, "verify"):
                self.assertNotRegex(encode(check), "cannot separate|contradicts|supports|subject|expected")
            if scope == "necessary" and verdict == "contradicts":
                self.assertIn("符合前提", report(snap))
                self.assertIn("外推边界", report(snap))

    def test_web_math_markup_is_distinct_from_a_changed_or_local_quote(self):
        from library import corroborates
        plain = "Test H0: a=0 and b=1."
        markup = r"Test H0: \( a=0 \) and \(b=1\)."
        lead = dict(kind="article", origin="handbook", version="2026", locator="§2 p.3", quote=plain)
        check = dict(status="matched", quote=markup, location="§2 p.3")
        self.assertTrue(corroborates(lead, check))
        self.assertTrue(corroborates(dict(lead, quote=markup), dict(check, quote=plain)))
        self.assertFalse(corroborates(dict(lead, kind="file"), check))
        for changed in (markup.replace("b=1", "b=-1"), markup.replace("a=0", "a≠0"),
                        markup.replace("H0", "not H0"), markup.replace("a=0", "a=2"),
                        markup.replace("and", "or"), markup.replace(r"\)", "")):
            self.assertFalse(corroborates(lead, dict(check, quote=changed)))
        self.assertFalse(corroborates(lead, dict(check, status="different")))

        class Markup(HostLookup):
            def reply(self, packet):
                data = super().reply(packet)
                if packet["action"] == "discover":
                    data["leads"][0].update(lead)
                if packet["action"] == "confirm":
                    data["checks"][0].update(check)
                return data

        self.start(dict(STUDY, requirements=["external"]))
        snap = self.play(Markup("working"))
        r = snap["state"]["research"]
        catalog = r["study"]["catalog"]
        key = next(iter(catalog))
        self.assertEqual(catalog[key]["quote_match"], "inline_math")
        self.assertEqual(r["study"]["sources"][key], plain)
        self.assertEqual(next(iter(r["searches"].values()))["checks"][0]["quote"], markup)
        self.assertIn("公式分隔符", report(snap))

    def test_keep_the_independently_read_context_and_reject_partial_numbers(self):
        from library import corroborates
        lead = dict(kind="article", origin="handbook", version="2026", locator="§2 p.3", quote="a=1")
        check = dict(status="matched", quote="a=10", location="§2 p.3")
        for value in ("a=10", "a=1.01", "a=1e6", "beta=1", "a=1,500"):
            self.assertFalse(corroborates(lead, dict(check, quote=value)), value)

        class Context(HostLookup):
            def reply(self, packet):
                result = super().reply(packet)
                if packet["action"] == "confirm":
                    result["checks"][0]["quote"] = "No shared data were validated."
                return result

        self.start(dict(STUDY, requirements=["external"]))
        snap = self.play(Context("working"))
        for full in self.inputs(snap, "full"):
            self.assertIn("No shared data were validated.", full["study"]["sources"].values())


class MissingSourceChoiceTests(Scenario):
    def test_supervisor_can_repair_a_failed_verification_before_any_expensive_work(self):
        class RetrySource(HostLookup):
            def reply(self, packet):
                answer = super().reply(packet)
                if packet["action"] == "confirm":
                    self.condition = "working"
                return answer

        self.start(dict(STUDY, requirements=["external", "independent"]))
        run = self.play(RetrySource("different_quote", ["discover", "finish"]))
        calls = run["calls"]
        self.assertEqual([c["packet"]["action"] for c in calls[:6]],
                         ["plan", "discover", "confirm", "decide", "discover", "confirm"])
        before = calls[3]["packet"]["inputs"]
        self.assertIn("external", before["source_gap"])
        self.assertEqual(before["predecision"]["suggested"], "discover")
        self.assertEqual(before["predecision"]["costs"]["discover"], 2)
        self.assertIn("provisional", before["choices"])
        self.assertEqual(self.inputs(run, "discover")[-1]["queries"], ["measure at 2 Hz"])
        self.assertIn("shared data", encode(self.inputs(run, "generate")[0]["study"]))
        self.assertEqual(run["state"]["revision"], 1)
        self.assertEqual([q["status"] for q in run["state"]["research"]["study"]["searches"]],
                         ["unverified", "found"])
        decision = audit(run)["allocation"]["outcomes"][0]
        self.assertEqual([job["action"] for job in decision["tasks"]], ["discover"])

    def test_researcher_can_get_a_conditional_result_or_stop_if_only_metadata_remains(self):
        for choice in ("provisional", "finish"):
            self.start(dict(STUDY, requirements=["external", "independent"]))
            snap = self.play(HostLookup("different_quote", [choice, "finish"]))
            plan = self.inputs(snap, "decide")[0]
            self.assertEqual(set(plan["choices"]), {"discover", "provisional", "finish"})
            self.assertIn("external", self.inputs(snap, "overview")[-1]["source_gap"])
            self.assertFalse(snap["samples"][-1]["eligible"])
            self.assertEqual(bool(self.inputs(snap, "verify")), choice == "provisional")
            self.assertEqual(snap["status"]["status"], "insufficient")
            self.assertEqual(audit(snap)["allocation"]["outcomes"][0]["choice"], choice)

    def test_failed_initial_search_can_resume_after_an_insufficient_overview(self):
        self.start(dict(STUDY, requirements=["external"]), budget=5)
        failed = self.play(HostLookup("different_quote"))
        self.assertEqual(failed["status"]["status"], "insufficient")
        self.assertFalse(self.inputs(failed, "generate"))
        with transaction(self.folder) as tx:
            tx.extend(24)
        final = self.play(HostLookup("working", ["discover", "finish"]))
        self.assertEqual(failed["calls"], final["calls"][:len(failed["calls"])])
        self.assertEqual(len(final["samples"][-1]["eligible"]), 2)
        self.assertEqual(final["status"]["status"], "complete")


class RepeatedPremises(Scenario):
    class FollowUp(Scripted):
        def __init__(self, replacement, *, first="unresolved"):
            super().__init__(["decompose/H000001", "finish"])
            self.replacement = replacement
            self.first = first
            self.followup = False

        def reply(self, packet):
            row = super().reply(packet)
            action = packet["action"]
            if action == "decompose" and "assessment" in packet["inputs"]["previous"]:
                self.followup = True
                known, open_item = row["questions"]
                row["questions"] = [known]
                if self.replacement:
                    row["questions"].append(dict(open_item, **self.replacement))
            if action == "verify" and packet["inputs"]["question"] != "calibrated?":
                row["status"] = "supports" if self.followup else self.first
            return row

    def test_omitting_or_reclassifying_an_unresolved_dependency_cannot_make_a_proposal_eligible(self):
        for replacement in [None, {"subject": "background"}, {"question": "different question?"}]:
            with self.subTest(replacement=replacement):
                self.start(dict(STUDY, requirements=["independent"]), workers=1)
                run = self.play(self.FollowUp(replacement))
                self.assertEqual(run["samples"][-1]["eligible"], [])
                self.assertIn("必要前提", report(run))
                current = self.inputs(run, "overview")[-1]
                self.assertIn("reset?", encode(current["pending_premises"]["H000001"]))

    def test_a_new_check_of_the_same_dependency_can_resolve_uncertainty_but_not_erase_a_refutation(self):
        for first, eligible in [("unresolved", ["H000001"]), ("contradicts", [])]:
            with self.subTest(first=first):
                self.start(dict(STUDY, requirements=["independent"]), workers=1)
                run = self.play(self.FollowUp(dict(question="reset?"), first=first))
                self.assertEqual(run["samples"][-1]["eligible"], eligible)
                if eligible:
                    again = self.inputs(run, "decompose")[-1]["pending_premises"]
                    self.assertEqual([q["question"] for q in again], ["reset?"])
                    self.assertNotIn("H000001", self.inputs(run, "overview")[-1]["pending_premises"])
                for check in self.inputs(run, "verify"):
                    self.assertNotIn("pending_premises", check)
                    self.assertNotIn("expected", encode(check))
                    self.assertNotIn("H000001", encode(check))

    def test_background_or_extrapolation_alone_does_not_check_the_required_prediction(self):
        class Background(Scripted):
            def draft(self, packet):
                result = super().draft(packet)
                if packet["action"] == "observation":
                    result["evidence"][0]["subject"] = scope
                return result

        for scope in ("background", "boundary", "alternative", "unclear", "necessary"):
            with self.subTest(scope=scope):
                self.start(dict(STUDY, requirements=["observation"]))
                run = self.play(Background())
                self.assertEqual(len(run["samples"][-1]["eligible"]), 2 if scope == "necessary" else 0)

    def test_reusing_the_same_checker_across_rounds_is_not_independent_followup(self):
        class Reused(self.FollowUp):
            async def complete(self, packet):
                result, receipt = await super().complete(packet)
                if packet["action"] == "verify":
                    receipt["context"] = "same checker of " + packet["inputs"]["question"]
                return result, receipt

        self.start(dict(STUDY, requirements=["independent"]), workers=1)
        run = self.play(Reused(dict(question="reset?")))
        latest = self.inputs(run, "integrate")[-1]
        self.assertEqual(latest["contexts"], "shared")
        self.assertEqual(run["samples"][-1]["eligible"], [])
        self.assertIn("shared", report(run))

    def test_predecision_can_target_an_unverified_required_dependency(self):
        self.start(dict(STUDY, requirements=["independent"]), workers=1)
        run = self.play(Scripted(["finish"]))
        decision = self.inputs(run, "decide")[0]
        self.assertEqual(decision["predecision"]["suggested"], "decompose/H000001")
        self.assertIn("reset?", encode(decision["pending_premises"]["H000001"]))
        self.assertEqual(run["state"]["research"]["decisions"][0]["choice"], "finish")
        self.assertEqual(len(self.inputs(run, "decompose")), 2)

    def test_extension_waits_for_a_fresh_synthesis_of_the_added_premise(self):
        class Supported(Scripted):
            def reply(self, packet):
                answer = super().reply(packet)
                if packet["action"] == "verify":
                    answer["status"] = "supports"
                return answer

        self.start(dict(STUDY, requirements=["independent"]), budget=7, workers=1)
        worker = Supported()
        first = self.play(worker)
        self.assertEqual(len(self.inputs(first, "verify")), 1)
        self.assertFalse(admitted(first["state"]["research"])[0])
        with transaction(self.folder) as tx:
            tx.extend(3, [8])
        pending = self.play(worker, until=8)
        self.assertEqual(len(self.inputs(pending, "verify")), 2)
        self.assertEqual(len(self.inputs(pending, "integrate")), 1)
        self.assertFalse(pending["samples"][-1]["eligible"])
        done = self.play(worker)
        self.assertEqual(len(self.inputs(done, "integrate")), 2)
        self.assertEqual(done["samples"][-1]["eligible"], ["H000001"])
        self.assertEqual(done["samples"][:2], pending["samples"])
