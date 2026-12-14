import unittest
from crux.config import prepare
from crux.evidence import citations, select, crossref_records

SOURCE = {"id":"S1","title":"A small trial","text":"Snow cooled the garden. Water was scarce.",
          "locator":"p.2","url":"https://example.org/report","access":"excerpt"}


class Scope(unittest.TestCase):
    def test_no_secret_fields_or_unpermitted_search(self):
        spec = {"goal":"Which mechanism could cool the garden?", "sources":[SOURCE]}
        self.assertEqual(prepare(spec)["search"], "local")
        for extra in ({"api_key": "x"}, {"search":"crossref"}, {"limits":{"workers":0}},
                      {"sources":[SOURCE,SOURCE]}, {"purpose":"rewrite the queue"},
                      {"limits":{"max_calls":True}}):
            with self.assertRaises(ValueError):
                prepare({**spec, **extra})
        self.assertEqual(prepare({**spec,"search":"crossref"}, allow_search=True)["search"], "crossref")

    def test_citations_must_be_from_the_actual_passages(self):
        chosen = select({"S1": SOURCE}, "water cooled")
        good = {"source":"S1","quote":"Snow cooled the garden.","claim":"observed cooling",
                "relation":"support"}
        self.assertEqual(citations([good], chosen), [good])
        for patch in ({"quote":"proof of cooling everywhere"}, {"source":"S3"}):
            with self.assertRaises(ValueError):
                citations([{**good, **patch}], chosen)

    def test_crossref_title_is_not_treated_as_observational_evidence(self):
        result = crossref_records({"message":{"items":[
            {"title":["No text"],"DOI":"10.1000/zero"},
            {"title":["Water"],"DOI":"10.1000/test","abstract":"<p>Test &amp; public data.</p>"},
        ]}})
        self.assertEqual([x["text"] for x in result], ["Test & public data."])
        self.assertEqual(result[0]["access"], "abstract")
