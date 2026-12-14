import asyncio
import tempfile
import unittest
from pathlib import Path

from crux.config import prepare
from crux.engine import execute
from crux.providers import Reply, ProviderError
from crux.store import Store
from test_science import CITE, DOC, proposal


class ScriptedPeer:
    """Synthetic boundary, no network. Direction changes with presentation, not turn."""
    def __init__(self):
        self.calls = []
        self.busy = self.peak = 0
        self.number = 0

    async def complete(self, call):
        self.calls.append(call)
        self.busy += 1
        self.peak = max(self.busy, self.peak)
        await asyncio.sleep(.001)
        self.busy -= 1
        answer = self.respond(call)
        return Reply(answer, "scripted", {"input_tokens":100,"output_tokens":20,"total_tokens":120})

    def respond(self, call):
        k = call.name
        if k in {"literature","grounding","expand","expert","assumptions",
                 "inspiration","combine","out_of_box","simplify","feasibility"}:
            self.number += 1
            return proposal(f"idea-{self.number}")
        if k == "generation_debate":
            if "alternatives" in call.schema["properties"]:
                return {"contribution":"Opening", "alternatives":["x","y","z"]}
            if "proposal" not in call.schema["properties"]:
                return {"contribution":"An objection"}
            self.number += 1
            return {"contribution":"HYPOTHESIS Improve it", "proposal":proposal(f"idea-{self.number}")}
        if k == "evidence_review":
            ids = call.schema["properties"]["checks"]["items"]["properties"]["id"]["enum"]
            return {"checks":[{"id":key,"verdict":"consistent","kind":"reported_fact",
                               "reason":"matched"} for key in ids]}
        if k == "neighbors":
            import json
            payload = json.loads(call.prompt.split("Task materials\n")[1].split("\n\n")[0])
            return {"edges":[{"id":i, "score":79, "reason":"similar"} for i in payload["others"]]}
        if k in ("pairwise", "ranking_debate"):
            import re
            x,y = re.findall(r'Hypothesis [12]:\s*\{.*?"title":"([^"]+)"',call.prompt)
            return {"statement":f"Compare outcomes. better idea: {1 if x < y else 2}"}
        if k == "strategy":
            props = call.schema["properties"]
            return {"action":props["action"]["enum"][0], "method":props["method"]["enum"][0],
                    "reason":"Need diversity", "focus":"an alternative"}
        if k == "overview":
            return {"summary":"Preliminary findings","directions":["test rivals"],"limitations":["simulation"],
                    "next_tests":["try an intervention"],"citations":[CITE]}
        return {
            "plan":{"objective":"test","boundaries":"fixed","criteria":["rigor"],"queries":["error"],
                    "priorities":["controls"]},
            "read":{"findings":"trend","gaps":["scope"],"citations":[CITE]},
            "premises":{"assumptions":[{"premise":"condition","prediction":"observation"}]},
            "subpremises":{"conditions":[{"parent":"condition","condition":"test","discriminant":"measure"}]},
            "screen":{"verdict":"pass","reason":"sound","query":"trial"},
            "full":{"verdict":"viable","novelty":"uncertain","known":["trend"],
                    "objections":["context"],"critique":"small","citations":[CITE]},
            "decompose":{"assumptions":[{"premise":"test","subassumption":"measure","critical":True}]},
            "verify":{"verdict":"plausible","reason":"grounded","citations":[CITE]},
            "observation":{"analysis":"neutral","conclusion":"neutral","citations":[CITE]},
            "simulation":{"steps":["first"], "failure":"selection","mitigation":"randomize"},
            "recurrent":{"verdict":"viable","critique":"rechecked","citations":[CITE]},
            "query":{"weakness":"mechanism", "query":"causality"},
            "meta":{"patterns":["selection"], "strengths":["credible"],
                    "actions":["add a holdout"], "gaps":["external validity"]},
        }[k]


class CompleteCycle(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)/"case"
        self.cfg = {"goal":"Can we reduce errors?", "sources":[DOC], "evolution":["feasibility"],
                    "limits":{"debate_turns":3, "max_ideas":5, "max_matches":8, "workers":3,
                              "meta_every":3, "max_matches_per_idea":6}}

    def start(self, client=None, **opts):
        Store.create(self.root, prepare(self.cfg, provider="fixture"))
        return asyncio.run(execute(self.root, client or ScriptedPeer(), **opts))

    def test_full_async_cycle(self):
        model = ScriptedPeer()
        s = self.start(model)
        self.assertEqual(s["phase"], "completed", s["stop"])
        self.assertTrue(1 < model.peak <= 3)
        self.assertEqual(len(s["ideas"]),5)
        self.assertEqual(len(s["edges"]),10)
        self.assertTrue(s["overviews"][-1]["final"])
        self.assertTrue(any(not v["final"] for v in s["overviews"]))
        self.assertGreaterEqual(len(s["feedback"]),2)
        self.assertTrue(any(v["origin"]=="evolution" for v in s["ideas"].values()))
        self.assertIn("expand", [v["method"] for v in s["ideas"].values()])
        self.assertTrue(all(0 < v["games"] <= 6 for v in s["ideas"].values()))
        self.assertIn("recurrent",[c.name for c in model.calls])
        self.assertTrue(any("add a holdout" in c.prompt for c in model.calls if c.name=="expand"))
        self.assertEqual(s["used"]["calls"],len(model.calls))
        self.assertEqual(s["used"]["tokens"],120*len(model.calls))
        self.assertEqual(s["used"]["held"],0)
        self.assertTrue(any(m["mode"]=="ranking_debate" for m in s["matches"]))
        self.assertTrue(all(m["status"]=="scored" for m in s["matches"]))
        self.assertGreater(len({tuple(t["weights"].values()) for t in s["statistics"]}), 1)
        with Store(self.root) as db:
            db.verify()
            self.assertEqual(db.pending(True), [])

    def test_interruption_and_resume_keep_budget_and_accepted_outputs(self):
        s = self.start(steps=8)
        self.assertEqual((s["phase"], s["stop"]), ("paused","step_limit"))
        raw = Store.snapshot(self.root)
        self.assertEqual(len(raw["attempts"]),8)
        self.assertFalse(any(j["status"]=="running" for j in raw["jobs"]))
        peer = ScriptedPeer()
        peer.number = 10
        final = asyncio.run(execute(self.root, peer))
        self.assertEqual(final["phase"], "completed")
        self.assertNotIn("plan", [c.name for c in peer.calls])
        self.assertEqual(Store.snapshot(self.root)["attempts"][:8],raw["attempts"])

    def test_hard_call_stop_leaves_queued_jobs_and_no_claim_of_success(self):
        self.cfg["limits"]["max_calls"] = 2
        s = self.start()
        self.assertEqual((s["phase"],s["stop"]), ("paused","max_calls"))
        self.assertEqual(s["used"]["calls"],2)
        self.assertFalse(s["overviews"])
        with Store(self.root) as db:
            self.assertTrue(db.pending())
            db.verify()

    def test_transport_loss_requires_an_explicit_decision(self):
        class Loss:
            async def complete(self, call):
                raise ProviderError("lost", uncertain=True)
        s = self.start(Loss())
        self.assertEqual(s["phase"],"paused")
        peer = ScriptedPeer()
        asyncio.run(execute(self.root,peer))
        self.assertEqual(peer.calls,[])
        with Store(self.root) as db:
            self.assertEqual(db.unresolved(),["plan:0"])
            db.resolve("plan:0","retry","No process left")
        next_state = asyncio.run(execute(self.root,peer,steps=1))
        self.assertEqual(next_state["used"]["calls"],2)
        attempts = Store.snapshot(self.root)["attempts"]
        self.assertEqual(attempts[0]["request"],attempts[1]["request"])

    def test_output_cutoff_retries_only_that_request_and_charges_both(self):
        class Cutoff(ScriptedPeer):
            async def complete(self, call):
                if not self.calls:
                    self.calls.append(call)
                    raise ProviderError("output_limit", usage={"input_tokens":2,
                                                              "output_tokens":call.max_output})
                return await super().complete(call)
        peer = Cutoff()
        s = self.start(peer,steps=2)
        self.assertEqual(len(peer.calls),2)
        self.assertEqual([c.name for c in peer.calls], ["plan","plan"])
        self.assertGreater(peer.calls[1].max_output,peer.calls[0].max_output)
        self.assertEqual(s["used"]["tokens"],122+peer.calls[0].max_output)
        with Store(self.root) as db:
            self.assertEqual([a["status"] for a in db.receipts()], ["failed","done"])
            db.verify()

    def test_report_replays_debates_and_rejects_even_a_recheckpointed_score(self):
        from crux.reporting import audit, publish
        self.start()
        with Store(self.root) as db:
            result = audit(db)
            self.assertEqual(result["edges"],10)
            self.assertGreater(result["scored"],0)
            self.assertIn("ranking_debate", result["templates"])
            publish(db)
            text = (self.root/"report.md").read_text(encoding="utf-8")
            self.assertIn("Preliminary findings",text)
            self.assertIn("证据状态",text)
            self.assertIn("调度决定",text)
            self.assertIn("新子代",text)
            self.assertIn("待验证",text)
            self.assertIn("Need diversity",text)
            self.assertIn("citations.json",text)
            self.assertIn("add a holdout",text)
            self.assertIn("idea-1",text)
            self.assertIn("S1", text)
            self.assertNotIn("api_key", text)
            with db.transaction():
                db.state["ideas"]["H2"]["elo"] = 9999
            with self.assertRaisesRegex(ValueError,"replay"):
                audit(db)

    def test_scientist_can_add_review_proposal_and_make_a_final_selection(self):
        from crux.scientist import steer
        self.start(steps=2)
        with Store(self.root) as db:
            steer(db,{"action":"direction","text":"Distinguish selection and feedback."})
            steer(db,{"action":"idea","text":"Another independent experiment."})
            with self.assertRaises(ValueError):
                steer(db,{"action":"review","id":"unknown","text":"reject"})
            original = db.state["expert"][:]
        peer = ScriptedPeer()
        state = asyncio.run(execute(self.root, peer,steps=22))
        key = next(iter(state["ideas"]))
        with Store(self.root) as db:
            steer(db, {"action":"review","id":key,"text":"Need a fixed pool."})
            self.assertEqual(original,db.state["expert"][:2])
        state = asyncio.run(execute(self.root,peer))
        self.assertEqual(state["phase"], "completed")
        self.assertTrue(any("Need a fixed pool." in c.prompt for c in peer.calls))
        with Store(self.root) as db:
            self.assertTrue(any(h["origin"]=="scientist" for h in db.state["ideas"].values()))
            before = dict(db.state["used"])
            steer(db,{"action":"select","id":key,"text":"Worth checking."})
            self.assertEqual(before, db.state["used"])
            self.assertEqual(db.state["expert"][-1]["action"],"select")

    def test_disagreement_cannot_take_the_only_match_available_to_a_child(self):
        class PositionBias(ScriptedPeer):
            def respond(self, call):
                if call.name == "ranking_debate":
                    return {"statement":"Order-sensitive. better idea: 1"}
                return super().respond(call)
        self.cfg["limits"].update(initial=2, max_ideas=3, max_matches=3, meta_every=2)
        self.cfg["evolution"] = ["out_of_box"]
        peer = PositionBias()
        s = self.start(peer)
        self.assertEqual(s["phase"], "completed")
        self.assertEqual([m["status"] for m in s["matches"]], ["scored","disputed","scored"])
        self.assertEqual(s["ideas"]["H3"]["method"], "out_of_box")
        self.assertIn("H3",s["matches"][-1]["pair"])
        self.assertEqual(s["matches"][1]["before"],s["matches"][1]["after"])
        self.assertTrue(all(h["games"] for h in s["ideas"].values()))

    def test_unreachable_coverage_is_explicit_and_never_ranked_as_complete(self):
        self.cfg["limits"].update(initial=2, max_ideas=2, max_matches=1, min_games=2)
        s = self.start()
        self.assertEqual((s["phase"],s["stop"]),("insufficient","coverage_shortfall"))
        self.assertEqual(s["shortfall"],{"H1":1,"H2":1})
        self.assertTrue(s["overviews"][-1]["final"])

    def test_call_forecast_keeps_an_overview_instead_of_half_a_debate(self):
        self.cfg["limits"].update(initial=2, max_ideas=2, max_calls=25)
        s = self.start()
        self.assertEqual(s["phase"], "completed")
        self.assertTrue(s["overviews"][-1]["final"])
        self.assertEqual(len(s["matches"]),1)
        self.assertEqual(s["stop"],"reserved_for_overview")
        self.assertLessEqual(s["used"]["calls"],25)

    def test_audit_reads_original_receipts_for_graph_transcripts_and_feedback(self):
        from crux.reporting import audit
        self.start()
        with Store(self.root) as db:
            for source, field, replacement in (
                    (next(iter(db.state["edges"].values())), "score", 12),
                    (db.state["comparisons"]["M1"]["turns"][0], 0, "Edited. "+
                     db.state["comparisons"]["M1"]["turns"][0][0]),
                    (db.state["feedback"][0], "actions", ["invented"]),
                    (db.state["plan"], "objective", "not the plan")):
                old = source[field]
                with db.transaction():
                    source[field] = replacement
                with self.assertRaisesRegex(ValueError,"receipt"):
                    audit(db)
                with db.transaction():
                    source[field] = old
            audit(db)

    def test_explicit_budget_raise_resumes_the_same_ledger_without_refund(self):
        self.cfg["limits"]["max_calls"] = 3
        self.start()
        with Store(self.root) as db:
            previous = db.receipts()
            for invalid in ({"max_calls":3},{"max_calls":True},{"max_ideas":30},{}):
                with self.assertRaises(ValueError):
                    db.extend(invalid,"must reject")
            db.extend({"max_calls":150},"continue after checking remaining study budget")
            self.assertEqual(db.state["spec"]["limits"]["max_calls"],3)
            self.assertEqual(db.limits()["max_calls"],150)
            self.assertEqual(db.receipts(),previous)
        peer = ScriptedPeer()
        peer.number = 7
        final = asyncio.run(execute(self.root,peer))
        self.assertEqual(final["phase"],"completed")
        self.assertEqual(final["used"]["calls"],3+len(peer.calls))
        with Store(self.root) as db:
            self.assertEqual(db.verify()["usage"]["reported_requests"],final["used"]["calls"])
            with self.assertRaises(ValueError):
                db.extend({"max_calls":200},"already done")

    def test_abstentions_stop_without_fabricating_a_leader(self):
        class Abstain(ScriptedPeer):
            def respond(self, call):
                if call.name == "pairwise":
                    return {"statement":"ABSTAIN"}
                return super().respond(call)
        self.cfg["limits"].update(initial=2, max_ideas=3, max_invalid_matches=2)
        s = self.start(Abstain())
        self.assertEqual((s["phase"],s["stop"]),("insufficient","no_valid_comparison"))
        self.assertEqual([m["status"] for m in s["matches"]],["invalid","invalid"])
        self.assertTrue(all(m["before"] == m["after"] for m in s["matches"]))
        self.assertFalse(any(h["games"] for h in s["ideas"].values()))
        self.assertFalse(s["overviews"])
        with Store(self.root) as db:
            from crux.reporting import audit
            self.assertEqual(audit(db)["outcomes"],{"invalid":2})

    def test_exhausted_evidence_does_not_certify_novelty(self):
        class AssertNovel(ScriptedPeer):
            def respond(self,call):
                answer = super().respond(call)
                if call.name == "full":
                    answer["novelty"] = "novel"
                return answer
        self.cfg.update(novelty_required=True, sources=[])
        self.cfg["limits"].update(initial=2, max_ideas=3)
        s = self.start(AssertNovel())
        self.assertEqual(s["phase"], "insufficient")
        self.assertTrue(s["citation_errors"])
        self.assertTrue(all(h["status"] == "rejected" and h["elo"] is None
                            for h in s["ideas"].values()))
        self.assertFalse(s["matches"])
