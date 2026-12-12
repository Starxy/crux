import unittest
from pathlib import Path

from crux.config import Config
from crux.files import load_inputs, parse_json, read_json
from crux.models import Hypothesis, Inputs, Pairwise, Proposal, ResearchQuestion, Review, Task

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "review-transfer"


class ContractTests(unittest.TestCase):
    def test_repository_contracts(self):
        templates = ROOT / "templates"
        Hypothesis.model_validate(read_json(templates / "hypothesis.example.json"))
        Task.model_validate(read_json(templates / "task.example.json"))
        config = Config.model_validate(read_json(templates / "workflow-config.json"))
        self.assertEqual(config.generation.workers, 3)
        for model in (Hypothesis, Review, Pairwise):
            schema = read_json(ROOT / "schemas" / f"{model.__name__.lower()}.schema.json")
            self.assertEqual(set(model.model_fields), set(schema["properties"]))
            self.assertEqual(set(model.model_json_schema()["required"]), set(schema["required"]))

    def test_known_evidence_only(self):
        inputs = load_inputs(EXAMPLE / "research-goal.md", "paper", EXAMPLE / "evidence.json", None)
        self.assertEqual(inputs.evidence_ids, {"E01", "E02", "E03"})
        with self.assertRaisesRegex(ValueError, "duplicate"):
            Inputs(question=inputs.question, evidence=inputs.evidence * 2)
        hypothesis = Hypothesis.model_validate(read_json(ROOT / "templates/hypothesis.example.json"))
        hypothesis.supporting_evidence.append("E99")
        with self.assertRaisesRegex(ValueError, "unknown evidence"):
            hypothesis.check_evidence(inputs.evidence_ids)
        data = hypothesis.model_dump(include=set(Proposal.model_fields))
        with self.assertRaises(ValueError):
            Proposal.model_validate(data)
        data["competing_explanations"] = ["不同的解释"]
        Proposal.model_validate(data)
        with self.assertRaises(ValueError):
            Proposal.model_validate(dict(data, status="supported"))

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
            {"execution": {"allow_remote_execution": True}},
            {"limits": {"max_retries": -1}},
            {"limits": {"max_agent_invocations": True}},
            {"limits": {"max_concurrent_agents": 0}},
            {"generation": {"workers": "3"}},
            {"evolution": {"max_rounds": 100}},
            {"ranking": {"extra": 24}},
        ):
            with self.subTest(spec=spec), self.assertRaises(ValueError):
                Config.model_validate(spec)
