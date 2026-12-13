import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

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

    def test_pages_follow_only_provider_cursors_and_stop_early(self):
        token = "next+/=&query=not_a_query"
        cross1 = {"message": {"items": [CROSS], "total-results": 2, "next-cursor": token}}
        cross2 = {"message": {"items": [dict(CROSS, DOI="10.1234/b")], "total-results": 2}}
        epmc1 = {"resultList": {"result": [PMC]}, "hitCount": 2, "nextCursorMark": token}
        epmc2 = {"resultList": {"result": [dict(PMC, doi="10.1234/b", pmcid="PMC2345")]}, "hitCount": 2}
        arxiv1 = ATOM.replace("<entry>", "<totalResults>2</totalResults><entry>")
        arxiv2 = arxiv1.replace("2501.01234", "2501.01235")
        raw = [json.dumps(cross1), json.dumps(cross2), arxiv1, arxiv2, json.dumps(epmc1), json.dumps(epmc2)]
        dest = self.root / "paged"
        with patch.object(search, "fetch", side_effect=raw) as get:
            report = json.loads(invoke("literature", "search", dest, "--online", "--query", "test",
                                       "--pages", 3, "--limit", 1))
            args = [parse_qs(urlsplit(call.args[0]).query) for call in get.call_args_list]
            self.assertEqual(len(args), 6)
            self.assertEqual(args[0]["cursor"], ["*"])
            self.assertEqual(args[1]["cursor"], [token])
            self.assertEqual(args[3]["start"], ["1"])
            self.assertEqual(args[5]["cursorMark"], [token])
            self.assertEqual(args[5]["query"], ["test"])
        self.assertEqual((report["hits"], report["works"]), (6, 4))
        log = read_json(dest / "search.json")["queries"]
        self.assertEqual([q["page_status"] for q in log], ["continued", "exhausted"] * 3)
        with patch.object(search, "fetch", side_effect=AssertionError):
            packet = read(dest, report["sha256"])[0]
        original = packet.search.results
        for bad in [original[:1], original[1:], [original[0], original[3]]]:
            packet.search.results = bad
            with self.assertRaises(ValueError):
                search.index(packet.search)

    def test_page_error_preserves_hits_and_caps_before_network(self):
        with patch.object(search, "fetch", side_effect=AssertionError):
            for extra in [("--query", "test", "--pages", 5), ("--query", "test", "--pages", 0),
                          ("--doi", "10.1234/a", "--pages", 2),
                          ("--query", "test", "--pages", 4, "--arxiv", "2501.01234")]:
                invoke("literature", "search", self.root/"bad", "--online", *extra, expected=2)
        for index, (cursor, failure) in enumerate([("*", "repeated_cursor"), (None, "invalid_cursor"),
                                                    ("p2", "http_429")]):
            dest = self.root / str(index)
            raw = json.dumps({"message":{"items":[CROSS], "total-results": 9, "next-cursor": cursor}})
            with patch.object(search, "fetch", side_effect=[raw, ValueError("http_429")]) as get:
                report = json.loads(invoke("literature", "search", dest, "--online", "--source", "crossref",
                                           "--query", "test", "--pages", 2, "--limit", 1, expected=1))
                self.assertEqual(get.call_count, 2 if cursor == "p2" else 1)
            self.assertEqual((report["status"], report["works"]), ("partial", 1))
            self.assertEqual(read_json(dest/"search.json")["queries"][-1]["error"], failure)
            invoke("literature", "verify", dest)

    def test_catalog_pagination_distinguishes_limits_from_end(self):
        catalog = self.root / "catalog.json"
        catalog.write_bytes(encode([dict(title=f"Study {i}", doi=f"10.1234/{i}") for i in range(5)]))
        for count, reason in [(2, "page_limit"), (3, "exhausted")]:
            dest = self.root / str(count)
            invoke("literature", "search", dest, "--catalog", catalog, "--query", "Study",
                   "--limit", 2, "--pages", count)
            works = read_json(dest/"works.json")
            self.assertEqual(len(works), min(count * 2, 5))
            self.assertEqual(read_json(dest/"search.json")["queries"][-1]["page_status"], reason)

    def test_rate_limit_stops_only_the_affected_provider(self):
        raw = json.dumps({"message": {"items": [CROSS], "total-results": 1}})
        dest = self.root / "limited"
        with patch.object(search, "fetch", side_effect=[raw, ValueError("http_429"), raw]) as get:
            invoke("literature", "search", dest, "--online", "--query", "one", "--query", "two",
                   "--source", "crossref", "--source", "arxiv", "--pages", 2, expected=1)
            self.assertEqual(get.call_count, 3)
        self.assertEqual([q["error"] for q in read_json(dest/"search.json")["queries"]],
                         [None, "http_429", None, "skipped_after_http_429"])
        invoke("literature", "verify", dest)

    def test_repeated_page_does_not_report_completed_coverage(self):
        raw = ATOM.replace("<entry>", "<totalResults>2</totalResults><entry>")
        dest = self.root / "duplicate"
        with patch.object(search, "fetch", side_effect=[raw, raw]):
            invoke("literature", "search", dest, "--online", "--query", "study", "--source", "arxiv",
                   "--limit", 1, "--pages", 3, expected=1)
        result = read_json(dest / "search.json")
        self.assertEqual((result["status"], result["works"]), ("partial", 1))
        self.assertEqual(result["queries"][-1]["error"], "repeated_page")

    def test_merge_is_offline_keeps_failures_and_reconstructs_each_parent(self):
        from crux.literature.cli import render

        first, second, dest = [self.root / name for name in ("a", "b", "merged")]
        with patch.object(search, "fetch", side_effect=[ATOM, ValueError("timeout"), ATOM]):
            a = json.loads(invoke("literature", "search", first, "--query", "title", "--query", "second",
                                  "--source", "arxiv", "--online", "--expect", "2501.01234", expected=1))
            b = json.loads(invoke("literature", "search", second, "--arxiv", "2501.01234v1", "--online",
                                  "--expect", "10.1234/unknown"))
        inputs = ("--input", first, a["sha256"], "--input", second, b["sha256"])
        with patch.object(search, "fetch", side_effect=AssertionError):
            result = json.loads(invoke("literature", "merge", dest, *inputs, expected=1))
            self.assertEqual((result["status"], result["works"], result["hits"]), ("partial", 1, 2))
            self.assertEqual(result["known_recall"], 0.5)
            rows = read_json(dest/"search.json")["queries"]
            self.assertEqual([q["original_query"] for q in rows], ["Q001", "Q002", "Q001"])
            self.assertEqual([q["search_sha256"] for q in rows], [a["sha256"], a["sha256"], b["sha256"]])
            self.assertEqual(rows[1]["error"], "timeout")
            self.assertEqual(rows[2]["searched_at"], read_json(second/"search.json")["timestamp"])
            packet = read(dest, result["sha256"])[0]
            packet.origins[0].timestamp = "altered"
            with self.assertRaisesRegex(ValueError, "reconstruct"):
                render(packet)
            for bad in [inputs[:3], inputs[:3]*2, (*inputs[:-1], "0"*64),
                        (*inputs[:3], "--input", dest, result["sha256"])]:
                invoke("literature", "merge", self.root/"never", *bad, expected=2)
            self.assertFalse((self.root/"never").exists())
