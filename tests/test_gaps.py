from unittest import TestCase
from unittest.mock import patch

from crux.files import encode, parse_json, read_json
from crux.literature import documents
from crux.storage import verify
from tests import test_evidence as evidence
from tests.test_skills import invoke


def question(**kw):
    return {
        "id": "G1", "basis": ["E01"], "limitation": "lab only", "origin": "inferred",
        "scope": "sample", "contribution": "Test on new data.",
        "comparisons": [dict(evidence="E01", relation="partial", rationale="different data")],
        "question": "Does it transfer?", "test": "independent replication", "falsifier": "effect reversed",
        "follow_up": ["Check closest methods"], "reviewer": "fixture", "reviewer_kind": "agent",
        **kw,
    }


class GapTests(TestCase):
    def setUp(self):
        self.fixture = evidence.EvidenceTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.root = self.fixture.root
        self.out = self.root / "gaps"

    def gaps(self, *items, expected=0):
        src = self.root / "gaps.json"
        src.write_bytes(encode(items))
        return invoke("literature", "gaps", self.fixture.audit, src, self.out, expected=expected)

    def test_coverage_and_conflict_detected_even_if_omitted(self):
        self.fixture.remote()
        self.fixture.check_rows([evidence.check(), evidence.check(2),
                                 evidence.check(1, id="E03", claim="Old result.", proposition="C02")])
        answer = parse_json(self.gaps(
            question(), question(id="G2", basis=["E03"], contribution="Old result",
                                 comparisons=[dict(evidence="E03", relation="partial", rationale="check")])
        ))
        self.assertEqual(answer["gaps"], {"G1": "conflict", "G2": "covered"})
        table = read_json(self.out / "gaps.json")["questions"]
        self.assertEqual(table["G2"]["covered_by"], ["E03"])
        self.assertEqual(table["G1"]["conflicts"], ["C01"])
        invoke("literature", "verify", self.out, "--sha256", answer["sha256"])
        args = [self.fixture.goal, "--gap", "G1", "--evidence", self.out]
        invoke("ideate", *args, "--skills", "--workspace", self.root)
        path = next(self.root.glob("projects/pilot/runs/*"))
        self.assertEqual(read_json(path/"literature.json")["gap"], table["G1"])
        self.assertEqual(verify(path)["status"], "succeeded")
        scope = read_json(path/"tasks/generate-1/1/request.json")["data"]["question"]["scope"]
        self.assertIn("conflict", scope[0])
        self.assertNotIn("One strong", scope[0])
        invoke("skills", "review", *args)
        invoke("check", *args[:-2], expected=2)
        invoke("check", *args[:-1], self.fixture.audit, expected=2)
        invoke("check", *args, "--gap", "G3", expected=2)

    def test_reject_fabricated_comparisons(self):
        self.fixture.remote()
        self.fixture.check_rows([evidence.check(), evidence.check(2, relation="context")])
        denial = dict(evidence="E02", relation="covered", rationale="same")
        for bad in [question(basis=["unknown"]), question(comparisons=[denial]), question(comparisons=[]),
                    question(test=" "), question(novel=True), question(comparisons=[dict(denial, evidence="X")])]:
            self.gaps(bad, expected=2)
        self.gaps(question(), question(id="g1"), expected=2)
        self.assertFalse(self.out.exists())

    def test_missing_body_and_empty_query_remain_unknown(self):
        f = self.fixture
        f.search = self.root / "s2"
        invoke("literature", "search", f.search, "--catalog", f.catalog,
               "--query", "fixture", "--query", "absent")
        with patch.object(documents, "fetch", side_effect=[evidence.HTML, ValueError("timeout")]):
            f.collect("--online", expected=1)
        f.check_rows([evidence.check(), evidence.check(2, anchors=[], relation="unknown")], expected=1)
        self.gaps(question(basis=["E02"]), expected=2)
        self.gaps(question(comparisons=[dict(evidence="E02", relation="partial", rationale="x")]), expected=2)
        self.gaps(question(), expected=1)
        result = read_json(self.out / "gaps.json")
        self.assertEqual(result["coverage"]["no_hits"], ["Q002"])
        self.assertEqual(result["coverage"]["no_body"], ["S002"])
        self.assertEqual(result["questions"]["G1"]["disposition"], "open_question")

    def test_completed_pagination_is_not_a_search_gap(self):
        f = self.fixture
        f.search = self.root / "paged"
        invoke("literature", "search", f.search, "--catalog", f.catalog, "--query", "fixture",
               "--limit", 1, "--pages", 3)
        f.remote()
        f.check_rows([evidence.check()])
        self.gaps(question())
        self.assertEqual(read_json(self.out / "gaps.json")["coverage"]["truncated"], [])
