import json
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from crux.files import digest, encode, parse_json, read_json
from crux.literature import documents
from crux.literature.cli import read
from crux.literature.inputs import research_inputs
from crux.storage import verify
from tests.test_contracts import EXAMPLE
from tests.test_skills import invoke

# Deliberately synthetic metadata and outcomes, only for offline protocol tests.
CATALOG = [
    {"title": "Fixture A", "arxiv": "2501.01234v1", "abstract": "Only the abstract."},
    {"title": "Fixture B", "pmcid": "PMC123456"},
]
HTML = """<html><head><title>Fixture A</title></head><body>
<h2>Results</h2><p>One <b>strong</b> result.</p>
<table><tr><td>Method</td><td>12.2%</td></tr></table></body></html>"""
XML = """<article><front><article-id pub-id-type="pmc">123456</article-id>
<article-title>Fixture B</article-title></front><body><sec><title>Evaluation</title>
<p>Contrary result.</p></sec></body></article>"""


def check(i=1, **kwargs):
    fields = dict(id=f"E0{i}", proposition="C01", work=f"S00{i}",
                  claim="A synthetic effect.", relation="support" if i == 1 else "contradict",
                  scope="test only", rationale="fixture annotation", reviewer="test", reviewer_kind="agent",
                  checked_at=datetime.now(UTC).date().isoformat(),
                  anchors=[dict(passage="P0001", excerpt="One strong" if i == 1 else "Contrary")])
    return dict(fields, **kwargs)


class EvidenceTests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.search = self.root / "search"
        self.collection = self.root / "collection"
        self.audit = self.root / "audit"
        self.screen = self.root / "screen.json"
        self.catalog = self.root / "catalog.json"
        self.catalog.write_bytes(encode(CATALOG))
        invoke("literature", "search", self.search, "--query", "fixture", "--catalog", self.catalog)
        self.choices = read_json(self.search / "screen-template.json")
        for c in self.choices:
            c.update(decision="include", reason="criterion 1")
        self.goal = EXAMPLE / "research-goal.md"

    def collect(self, *args, expected=0):
        self.screen.write_bytes(encode(self.choices))
        return invoke("literature", "collect", self.search, self.screen, self.collection,
                      *args, expected=expected)

    def check_rows(self, rows, expected=0):
        src = self.root / "checks.json"
        src.write_bytes(encode(rows))
        return invoke("literature", "audit", self.collection, src, self.audit, expected=expected)

    def remote(self):
        with patch.object(documents, "fetch", side_effect=[HTML, XML]) as get:
            r = parse_json(self.collect("--online"))
            self.assertEqual(r["full_texts"], 2)
            self.assertEqual(get.call_count, 2)

    def test_anchored_machine_review_and_workflows(self):
        self.remote()
        with patch.object(documents, "fetch", side_effect=AssertionError):
            matched = parse_json(invoke("literature", "find", self.collection, "12.2%"))
            self.assertEqual(matched["matches"][0]["passage"], "P0002")
            result = parse_json(self.check_rows([check()]))
            self.assertEqual(result["unresolved"], 1)
            first, provenance = research_inputs(self.goal, "demo", self.audit, None, result["sha256"])
            self.assertEqual(first.evidence[0].verification_status, "fulltext_checked")
            self.assertEqual(provenance["trace"]["E01"]["queries"][0]["term"], "fixture")
            args = (self.goal, "--evidence", self.audit, "--evidence-sha256", result["sha256"])
            invoke("check", *args)
            invoke("skills", "review", *args)
            invoke("assess", *args, "--skills", "--workspace", self.root)
            run = next(self.root.glob("projects/pilot/runs/*"))
            self.assertEqual(read_json(run / "literature.json"), provenance)
            self.assertEqual(verify(run)["decisions"][0]["outcome"], "eligible")
            self.assertNotIn("fixture annotation", (run / "tasks/assess-domain/1/request.json").read_text("utf8"))
        invoke("check", self.goal, "--evidence", self.collection, expected=2)
        invoke("check", self.goal, "--evidence", self.audit, "--evidence-sha256", "0"*64, expected=2)

    def test_conflicting_studies_remain_and_block(self):
        for c in self.choices:
            c["study"] = "same-study"
        self.remote()
        self.check_rows([check(reviewer_kind="human"), check(2)])
        report = read_json(self.audit / "audit.json")
        self.assertEqual(report["metrics"]["conflicts"], 1)
        self.assertEqual(report["metrics"]["support_rate"], 0)
        self.assertEqual(report["propositions"]["C01"]["study_groups"], ["same-study"])
        invoke("assess", self.goal, "--evidence", self.audit, "--workspace", self.root)
        self.assertEqual(verify(next(self.root.glob("projects/pilot/runs/*")))["decisions"][0]["outcome"],
                         "blocked")

    def test_claim_must_point_to_actual_text_and_work(self):
        self.remote()
        for rows in [[check(work="S002")], [check(work="X")], [check(anchors=[])],
                     [check(anchors=[dict(passage="P0001", excerpt="Wrong number")])],
                     [check(), check(2, claim="different")], [check(), check(2, id="e01")],
                     [check(source_sha256="0"*64)], [check(checked_at="2999-12-12")]]:
            self.check_rows(rows, expected=2)
            self.assertFalse(self.audit.exists())
        self.check_rows([check(reviewer_kind="human")])
        self.assertEqual(read_json(self.audit/"audit.json")["metrics"]["support_rate"], 1.0)
        self.assertEqual(read_json(self.audit/"evidence.json")[0]["verification_status"], "claim_verified")

    def test_failed_source_and_abstract_cannot_verify_claim(self):
        with patch.object(documents, "fetch", side_effect=[ValueError("http_403"), "<article/>"]):
            summary = parse_json(self.collect("--online", expected=1))
        self.assertEqual(summary["full_texts"], 0)
        self.assertEqual(summary["unavailable"]["S001"], "http_403")
        self.assertEqual(read_json(self.collection/"documents.json")["S001"]["access"], "abstract")
        row = check(anchors=[{"passage":"P0001", "excerpt":"Only the abstract."}])
        self.check_rows([row], expected=2)
        self.check_rows([dict(row, relation="unknown")], expected=1)
        self.assertNotIn("claim_verified", (self.audit / "evidence.json").read_text())

    def test_screening_and_restricted_local_paths(self):
        self.choices[0]["file"] = "../outside.txt"
        self.collect(expected=2)
        self.collect("--documents", self.root, expected=2)
        self.choices[0]["file"] = "paper.txt"
        (self.root / "paper.txt").write_text("Fixture A\n\nOne strong result.")
        self.choices[1]["decision"] = "exclude"
        self.choices[1]["reason"] = None
        self.collect("--documents", self.root, expected=2)
        self.choices[1]["reason"] = "not relevant"
        with patch.object(documents, "fetch", side_effect=AssertionError):
            self.collect("--documents", self.root)
        self.check_rows([check(anchors=[{"passage": "P0002", "excerpt": "One strong"}])])
        self.assertEqual(read_json(self.audit / "audit.json")["trace"]["E01"]["file_sha256"],
                         digest((self.root/"paper.txt").read_bytes()))
        self.assertEqual(read(self.audit)[1]["included"], 1)

    def test_misbound_titles_and_ids(self):
        with patch.object(documents, "fetch", side_effect=[HTML.replace("Fixture A", "Other"),
                                                         XML.replace("123456","999999")]):
            result = json.loads(self.collect("--online", expected=1))
        self.assertEqual(result["unavailable"], {"S001": "title_mismatch", "S002": "wrong_pmcid"})

    def test_conflicting_assessments_cannot_be_split_by_renaming_claim(self):
        self.remote()
        for other in [check(2, proposition="C02"), check(2, proposition="c01"),
                      check(2, proposition="C02", claim="A  SYNTHETIC effect。")]:
            self.check_rows([check(reviewer_kind="human"), other], expected=2)
            self.assertFalse(self.audit.exists())

    def test_unreadable_local_file_preserves_remaining_sources(self):
        for choice, name in zip(self.choices, ["broken.pdf", "valid.md"], strict=True):
            choice["file"] = name
        (self.root / "broken.pdf").write_bytes(b"incorrect format")
        (self.root / "valid.md").write_text("Fixture B\n\nContrary result.")
        result = parse_json(self.collect("--documents", self.root, expected=1))
        self.assertEqual(result["full_texts"], 1)
        docs = read_json(self.collection / "documents.json")
        self.assertEqual(docs["S001"]["file_sha256"], digest(b"incorrect format"))
        self.assertEqual(docs["S001"]["access"], "abstract")
        self.check_rows([check(2, anchors=[dict(passage="P0002", excerpt="Contrary")])], expected=1)
        self.assertEqual(read(self.audit)[1]["source_access_rate"], 0.5)

    def test_local_abstract_or_wrong_arxiv_version_not_body(self):
        self.choices[0]["file"] = "paper.md"
        self.choices[1].update(decision="exclude")
        for i, (body, error) in enumerate([
            ("Fixture A", "no_readable_body"),
            ("Fixture A\n\nAbstract\n\nOnly the abstract.", "no_readable_body"),
            ("Fixture A\narXiv:2501.01234v2\n\nDifferent run.", "wrong_arxiv"),
        ]):
            self.collection = self.root / f"local-{i}"
            (self.root / "paper.md").write_text(body)
            result = parse_json(self.collect("--documents", self.root, expected=1))
            self.assertEqual(result["unavailable"], {"S001": error})

    def test_rate_limit_keeps_other_fulltext_channel_available(self):
        self.catalog.write_bytes(encode(CATALOG + [{"title": "Fixture C", "arxiv": "2501.01235v1"}]))
        self.search = self.root / "with-third"
        invoke("literature", "search", self.search, "--query", "fixture", "--catalog", self.catalog)
        self.choices.append(dict(work="S003", hit="R003", decision="include", reason="same criterion"))
        with patch.object(documents, "fetch", side_effect=[ValueError("http_429"), XML]) as get:
            result = parse_json(self.collect("--online", expected=1))
            self.assertEqual(get.call_count, 2)
        self.assertEqual(result["full_texts"], 1)
        self.assertEqual(result["unavailable"], {"S001": "http_429", "S003": "skipped_after_http_429"})

    def test_html_version_and_jats_doi_must_match_when_present(self):
        self.catalog.write_bytes(encode([CATALOG[0], dict(CATALOG[1], doi="10.1234/one")]))
        self.search = self.root / "with-doi"
        invoke("literature", "search", self.search, "--query", "fixture", "--catalog", self.catalog)
        wrong = '<a href="/abs/2501.01234v2" title="Back to abstract page">Abstract</a>'
        jats_id = '<article-id pub-id-type="doi">10.1234/two</article-id>'
        with patch.object(documents, "fetch", side_effect=[
            HTML.replace("<body>", "<body>" + wrong), XML.replace("<front>", "<front>" + jats_id)
        ]):
            result = parse_json(self.collect("--online", expected=1))
        self.assertEqual(result["unavailable"], {"S001": "wrong_arxiv", "S002": "wrong_doi"})

    def test_html_abstract_navigation_and_references_do_not_support_body_claims(self):
        page = """<html><title>Fixture A</title><body>
        <p>Page widget.</p><article><div class="ltx_abstract"><p>Short summary</p></div>
        <h2>Results</h2><p>One strong result.</p>
        <section class="ltx_bibliography"><p>Related citation.</p></section></article></body></html>"""
        with patch.object(documents, "fetch", side_effect=[page, XML]):
            self.collect("--online")
        blocks = read_json(self.collection/"documents.json")["S001"]["passages"]
        self.assertEqual([row.get("access", "body") for row in blocks.values()],
                         ["metadata", "abstract", "body", "metadata"])
        self.assertEqual(parse_json(invoke("literature", "find", self.collection, "widget"))["count"], 0)
        match = parse_json(invoke("literature", "find", self.collection, "Short summary"))["matches"][0]
        self.assertEqual(match["access"], "abstract")
        abstract = {"passage":"P0002", "excerpt":"Short summary"}
        body = {"passage":"P0003", "excerpt":"One strong"}
        for anchors in [[dict(passage="P0001", excerpt="widget")], [abstract], [abstract, body],
                        [dict(passage="P0004", excerpt="citation")]]:
            self.check_rows([check(anchors=anchors)], expected=2)
        self.check_rows([check(anchors=[body]),
                         check(id="E03", relation="context", anchors=[abstract])])
        result = read_json(self.audit/"audit.json")["trace"]
        self.assertEqual(result["E01"]["verification_status"], "fulltext_checked")
        self.assertEqual(result["E03"]["access"], "abstract")
        self.assertNotEqual(result["E03"]["verification_status"], "fulltext_checked")

    def test_abstract_only_html_falls_back_and_v1_packets_replay(self):
        from crux.bundles import publish
        from crux.literature.cli import render

        page = """<title>Fixture A</title><article><h2>Abstract</h2><p>Only an abstract</p></article>"""
        with patch.object(documents, "fetch", side_effect=[page, XML]):
            result = parse_json(self.collect("--online", expected=1))
        self.assertEqual(result["unavailable"], {"S001": "no_readable_body"})
        packet = read(self.collection)[0]
        self.assertEqual(packet.version, 2)
        packet.version = 1
        packet.collection.documents["S001"].raw = page.replace("</article>", "<h2>Body</h2><p>Text.</p></article>")
        legacy = self.root / "legacy"
        publish(legacy, render(packet)[0])
        self.assertEqual(read(legacy)[0].version, 1)
        self.assertNotIn("access", read_json(legacy / "documents.json")["S001"]["passages"]["P0001"])
        self.collection = legacy
        self.check_rows([check(anchors=[dict(passage="P0001", excerpt="Only an abstract")])], expected=2)
        self.check_rows([check(anchors=[dict(passage="P0002", excerpt="Text.")])])
        self.assertEqual(read(self.audit)[0].version, 2)

    def test_recompute_even_if_manifest_rewritten(self):
        self.remote()
        self.check_rows([check()])
        changed = self.audit / "evidence.json"
        changed.write_bytes(encode([]))
        manifest = self.audit / "manifest.json"
        hashes = read_json(manifest)
        hashes["evidence.json"] = digest(changed.read_bytes())
        manifest.write_bytes(encode(hashes))
        with self.assertRaisesRegex(ValueError, "do not replay"):
            read(self.audit)
