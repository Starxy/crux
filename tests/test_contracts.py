import unittest

from crux.config import Config
from crux.files import load_inputs, parse_json, read_json
from crux.models import Hypothesis, Inputs, Pairwise, Proposal, ResearchQuestion, Review, ScientistInput
from crux.workflow.dialogue import Exchange
from crux.workflow.feedback import Findings
from crux.workflow.generation import Draft, Proposals, Revisions
from crux.workflow.plan import Overview, ResearchPlan
from crux.workflow.proximity import Links
from crux.workflow.reflection import LiteratureReviews, ReviewBatch, VerificationReviews
from crux.workflow.tournament import Comparison
from tests.support import EXAMPLE, ROOT


class ContractTests(unittest.TestCase):
    def test_structured_outputs_are_closed_and_all_fields_are_required(self):
        def check(node):
            if isinstance(node, dict):
                if node.get("type") == "object":
                    self.assertIs(node["additionalProperties"], False)
                    self.assertEqual(set(node["required"]), set(node["properties"]))
                for value in node.values():
                    check(value)
            elif isinstance(node, list):
                for value in node:
                    check(value)

        for model in (ResearchPlan, Proposals, Draft, ReviewBatch, LiteratureReviews, VerificationReviews,
                      Links, Exchange, Comparison, Findings, Revisions, Overview):
            with self.subTest(model=model.__name__):
                check(model.model_json_schema())

    def test_repository_contracts(self):
        config = Config.model_validate(read_json(ROOT / "templates/workflow-config.json"))
        self.assertEqual(config.generation.workers, 3)
        for model in (Hypothesis, Review, Pairwise):
            schema = read_json(ROOT / "schemas" / f"{model.__name__.lower()}.schema.json")
            self.assertEqual(model.model_json_schema(), schema)

    def test_known_evidence_only(self):
        inputs = load_inputs(EXAMPLE / "research-goal.md", "demo", EXAMPLE / "evidence.json", None)
        self.assertEqual(inputs.evidence_ids, {"E01", "E02", "E03"})
        with self.assertRaisesRegex(ValueError, "duplicate"):
            Inputs(question=inputs.question, evidence=inputs.evidence * 2)
        proposal = ScientistInput.model_validate(read_json(EXAMPLE/"scientist.json")).hypotheses[0]
        proposal.supporting_evidence.append("E99")
        with self.assertRaisesRegex(ValueError, "unknown evidence"):
            proposal.check_evidence(inputs.evidence_ids)
        with self.assertRaises(ValueError):
            Proposal.model_validate(dict(proposal.model_dump(), status="supported"))

    def test_strict_input(self):
        for bad in ('{"a":1,"a":2}', "NaN", "[Infinity]", "true trailing"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                parse_json(bad)
        for name in ("..", "../out", "C:escape", "con", "LpT2", "a/b", "a\\b"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                ResearchQuestion(project_id=name, statement="goal")
        with self.assertRaises(ValueError):
            ResearchQuestion(project_id="ok", statement="  ")

    def test_configuration_cannot_grant_permissions_or_unbounded_work(self):
        for spec in (
            {"execution": {"default_backend": "codex"}},
            {"execution": {"allow_gpu": True}},
            {"agent_mode": "single"}, {"preset": "compact"},
            {"limits": {"max_retries": -1}},
            {"limits": {"max_agent_invocations": True}},
            {"limits": {"max_concurrent_agents": 0}},
            {"generation": {"workers": "3"}},
            {"generation": {"strategies": []}},
            {"evolution": {"max_rounds": 100}},
            {"ranking": {"extra": 24}},
        ):
            with self.subTest(spec=spec), self.assertRaises(ValueError):
                Config.model_validate(spec)
