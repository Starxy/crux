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

    def test_editorial_context_is_visible_but_never_quotable(self):
        ref = {"source":"S1", "quote":"theory", "claim":"proposed", "relation":"context"}
        note = {**SOURCE, "commentary": "Our theory"}
        config = prepare({"goal":"Why?", "sources":[note]})
        doc = select({"S1": config["sources"][0]}, "water")[0]
        self.assertEqual(doc["commentary"], "Our theory")
        with self.assertRaises(ValueError):
            citations([ref], [doc])
        old = {**SOURCE, "text": SOURCE["text"]+" / Crux curator note, not a direct quotation: theory"}
        with self.assertRaises(ValueError):
            citations([ref], [old])
        with self.assertRaises(ValueError):
            prepare({"goal":"Why?", "sources":[old]})

    def test_author_suggestions_use_credited_review_sources_only(self):
        from crux.meta import contact_options
        s = {"sources":{"S1":{**SOURCE,"authors":["Jane Doe"]},
                        "S2":{**SOURCE,"id":"S2","authors":["Unreviewed"]}},
             "reviews":{"H1":[{"kind":"full","answer":{"citations":[
                 {"source":"S1","quote":"Water was scarce.","claim":"dry", "relation":"context"}]}}]}}
        choices = contact_options(s, ["H1"])
        self.assertEqual(len(choices),1)
        self.assertEqual(choices[0]["author"], "Jane Doe")
        self.assertEqual(choices[0]["source"], "S1")
        self.assertFalse(contact_options(s,[]))
