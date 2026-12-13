import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from crux.files import encode, read_json
from crux.literature import search
from crux.literature.cli import read
from crux.literature.sources import NoRedirect, Paper, Query, Result, fetch, parse_result
from tests.test_skills import invoke

ATOM = """<feed xmlns="http://www.w3.org/2005/Atom">
    <entry><id>http://arxiv.org/abs/2501.01234v1</id><title>Same title</title>
    <author><name>T. Author</name></author><published>2025-01-02</published>
    <summary>Example abstract</summary></entry></feed>"""
CROSS = {"title": ["Same title"], "DOI": "10.1234/Test", "published": {"date-parts": [[2025]]},
         "updated-by": [{"type": "correction"}]}
PMC = {"title": "Same title", "doi": "10.1234/test", "pmcid": "PMC123456",
       "authorList": {"author": [{"fullName": "Test Author"}]}, "pubYear": "2025"}


class LiteratureTests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_multi_source_versions_recall_and_snapshot(self):
        sources = [json.dumps({"message": {"items": [CROSS], "total-results": 15}}), ATOM,
                   json.dumps({"resultList": {"result": [PMC]}, "hitCount": 1}),
                   ATOM.replace("v1", "v2")]
        dest = self.root / "search"
        with patch.object(search, "fetch", side_effect=sources) as get:
            result = json.loads(invoke("literature", "search", dest, "--query", "A & B", "--online",
                                       "--arxiv", "2501.01234v2", "--expect", "doi:10.1234/test",
                                       "--expect", "2501.01234v2", "--expect", "10.4444/absent"))
            self.assertEqual(get.call_count, 4)
            self.assertIn("A+%26+B", get.call_args_list[0].args[0])
        self.assertEqual((result["works"], result["hits"], result["known_recall"]), (2, 4, 2/3))
        first, second = read_json(dest / "works.json")
        self.assertEqual(first["related"], [second["id"]])
        self.assertEqual(first["hits"][0]["paper"]["notices"], ["correction"])
        self.assertEqual(first["hits"][1]["paper"]["pmcid"], "PMC123456")
        self.assertEqual([h["paper"]["arxiv"] for h in second["hits"]], ["2501.01234v1", "2501.01234v2"])
        with patch("urllib.request.build_opener", side_effect=AssertionError):
            invoke("literature", "verify", dest, "--sha256", result["sha256"])
            invoke("literature", "verify", dest, "--sha256", "0"*64, expected=2)
        (dest / "works.json").write_text("[]")
        with self.assertRaisesRegex(ValueError, "changed artifact"):
            read(dest)

    def test_empty_error_and_partial_are_different(self):
        for i, (raw, status) in enumerate([
            ('{"message":{"items":[]}}', "empty"),
            ("bad JSON", "failed"), (ValueError("http_429"), "failed"),
            (json.dumps({"message": {"items": [CROSS, {}]}}), "partial"),
        ]):
            with patch.object(search, "fetch", side_effect=[raw]):
                result = json.loads(invoke("literature", "search", self.root/str(i), "--query", "x",
                                           "--source", "crossref", "--online",
                                           expected=0 if status == "empty" else 1))
                self.assertEqual(result["status"], status)
                self.assertIsNone(result["known_recall"])
            invoke("literature", "verify", self.root/str(i))

    def test_limited_offline_and_no_overwrite(self):
        catalog = self.root / "catalog.json"
        catalog.write_bytes(encode([{"title": "Paper title", "doi": "https://doi.org/10.1234/a"}]))
        dest = self.root / "directory"
        with patch.object(search, "fetch", side_effect=AssertionError):
            args = ("literature", "search", dest)
            invoke(*args, "--query", "title", "--limit", 26, "--online", expected=2)
            invoke(*args, "--arxiv", "../bad", "--online", expected=2)
            invoke(*args, "--online", "--source", "arxiv", "--doi", "10.1234/a", expected=2)
            invoke(*args, "--query", "title", "--catalog", catalog)
            self.assertEqual(read(dest)[1]["works"], 1)
            invoke(*args, "--query", "title", "--online", expected=2)

    def test_identifier_mismatch_and_untrusted_xml(self):
        q = Query(kind="arxiv", term="2501.01234v2", source="arxiv", limit=1)
        for raw in [ATOM, '<!DOCTYPE xml [<!ENTITY t "x">]><feed/>', "<html/>"]:
            hits, _, error = parse_result(Result(query=q, url=q.url(), raw=raw))
            self.assertFalse(hits)
            self.assertTrue(error)
        self.assertIn("2501.01234", Paper(title="A", doi="10.48550/arXiv.2501.01234").keys())
        self.assertIsNone(NoRedirect().redirect_request(None))
        with self.assertRaises(ValueError):
            fetch("https://example.org/paper")
