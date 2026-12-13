from unittest import TestCase
from unittest.mock import patch

from crux.files import encode, parse_json, read_json
from crux.literature import documents
from crux.methods import read_skill
from tests import test_evidence as evidence
from tests.test_skills import invoke


class FormTests(TestCase):
    def setUp(self):
        self.fixture = f = evidence.EvidenceTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.screen = f.root / "screen-form"
        self.checks = f.root / "checks-form"
        self.claim = "A synthetic effect."

    def prepare(self, source, destination, *args, expected=0):
        return invoke("literature", "prepare", source, destination, *args, expected=expected)

    def test_standalone_screening_and_checks_round_trip(self):
        f = self.fixture
        with patch.object(documents, "fetch", side_effect=AssertionError):
            generated = parse_json(self.prepare(f.search, self.screen))
            self.assertEqual(generated["rows"], 2)
            self.assertEqual((self.screen/"SKILL.md").read_text("utf8"), read_skill("crux-literature")[1])
        screen = self.screen / "screen.json"
        content = read_json(screen)
        self.assertEqual(content["parent_sha256"], generated["parent_sha256"])
        self.assertEqual(content["choices"][0]["decision"], "pending")
        content["choices"] = f.choices
        screen.write_bytes(encode(content))
        with patch.object(documents, "fetch", side_effect=[evidence.HTML, evidence.XML]):
            collected = parse_json(invoke("literature", "collect", f.search, screen, f.collection, "--online"))
        with patch.object(documents, "fetch", side_effect=AssertionError):
            prepared = parse_json(self.prepare(f.collection, self.checks, "--claim", self.claim,
                                               "--sha256", collected["sha256"]))
        self.assertEqual(prepared["skill"], read_skill("crux-evidence")[0])
        self.assertEqual(read_json(self.checks/"row.schema.json")["title"], "Check")
        form = self.checks / "checks.json"
        data = read_json(form)
        self.assertEqual(data["parent_sha256"], collected["sha256"])
        self.assertEqual(len(data["checks"]), 2)
        docs = read_json(f.collection / "documents.json")
        for i, row in enumerate(data["checks"], 1):
            self.assertEqual(row["source_sha256"], docs[row["work"]]["content_sha256"])
            for key in ("scope", "rationale", "relation", "reviewer", "reviewer_kind", "checked_at"):
                self.assertIsNone(row[key])
            decision = evidence.check(i)
            for field in ("anchors", "scope", "rationale", "relation", "reviewer", "reviewer_kind", "checked_at"):
                row[field] = decision[field]
        args = ("literature", "audit", f.collection, form, f.audit)
        invoke(*args, expected=2)  # On disk the rows are still blank.
        self.assertFalse(f.audit.exists())
        form.write_bytes(encode(data))
        result = parse_json(invoke(*args))
        self.assertEqual((result["claims"], result["conflicts"]), (1, 1))
        invoke("literature", "verify", f.audit, "--sha256", result["sha256"])
        self.prepare(f.audit, f.root / "ignored", expected=2)

    def test_forms_are_not_interchangeable_between_batches_with_identical_ids(self):
        f = self.fixture
        self.prepare(f.search, self.screen)
        other = f.root / "another"
        invoke("literature", "search", other, "--catalog", f.catalog, "--query", "fixture", "--limit", 3)
        self.assertEqual(read_json(f.search / "works.json"), read_json(other / "works.json"))
        form = self.screen / "screen.json"
        form.write_bytes(encode(dict(read_json(form), choices=f.choices)))
        with patch.object(documents, "fetch", side_effect=AssertionError):
            invoke("literature", "collect", other, form, f.collection, "--online", expected=2)
        self.assertFalse(f.collection.exists())
        f.remote()
        self.prepare(f.collection, self.checks, "--claim", self.claim)
        bad = dict(read_json(self.checks/"checks.json"), parent_sha256="0"*64, checks=[evidence.check()])
        (self.checks/"checks.json").write_bytes(encode(bad))
        invoke("literature", "audit", f.collection, self.checks/"checks.json", f.audit, expected=2)
        self.assertFalse(f.audit.exists())

    def test_require_claims_only_after_collection_and_write_once(self):
        f = self.fixture
        self.prepare(f.search, self.screen, "--sha256", "0"*64, expected=2)
        self.prepare(f.search, self.screen, "--claim", "test", expected=2)
        self.prepare(f.search, self.screen)
        self.prepare(f.search, self.screen, expected=2)
        f.remote()
        for args in [(), ("--claim", " "), ("--claim", "X", "--claim", "x.")]:
            self.prepare(f.collection, self.checks, *args, expected=2)
        self.prepare(f.collection, self.checks, "--claim", "X", "--claim", "Y")
        rows = read_json(self.checks / "checks.json")["checks"]
        self.assertEqual(len({c["id"] for c in rows}), 4)
        self.assertEqual([c["proposition"] for c in rows], ["C001", "C001", "C002", "C002"])

    def test_merged_query_origins_survive_screening_and_audit_without_parent_directories(self):
        f = self.fixture
        first = parse_json(invoke("literature", "verify", f.search))
        second = parse_json(invoke("literature", "search", f.root/"more", "--query", "Only",
                                   "--catalog", f.catalog))
        merged = f.root / "merged"
        report = parse_json(invoke("literature", "merge", merged, "--input", f.search, first["sha256"],
                                   "--input", f.root/"more", second["sha256"], "--expect", "2501.01234v1"))
        self.assertEqual((report["works"], report["hits"], report["known_recall"]), (2, 3, 1.0))
        f.search.rename(f.root/"archived-first")
        (f.root/"more").rename(f.root/"archived-second")
        f.search = merged
        self.prepare(merged, self.screen, "--sha256", report["sha256"])
        f.choices = read_json(self.screen/"screen.json")["choices"]
        for choice in f.choices:
            choice.update(decision="include", reason="test")
        f.remote()
        result = parse_json(f.check_rows([evidence.check()]))
        invoke("literature", "verify", f.audit, "--sha256", result["sha256"])
        queries = read_json(f.audit/"audit.json")["trace"]["E01"]["queries"]
        self.assertEqual([q["search_sha256"] for q in queries], [first["sha256"], second["sha256"]])
        self.assertEqual([q["id"] for q in queries], ["Q001", "Q002"])
