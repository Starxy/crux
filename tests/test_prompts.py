import unittest

from crux.prompts import catalog, render


class PaperPrompts(unittest.TestCase):
    def test_every_published_prompt_is_pinned_including_continuations(self):
        self.assertEqual(len(catalog()), 18)
        self.assertEqual(sum(a["note"].startswith("9.") for a in catalog().values()), 8)
        self.assertTrue(render("generation_debate", goal="test", preferences="x",
                               instructions="y", reviews_overview="z", transcript="",
                               idea_attributes="testable").rstrip().endswith("Your Turn:"))
        self.assertIn("disproved", render("observation", article="a", hypothesis="h"))
        self.assertIn("CORE CONTRIBUTION", render("feasibility", goal="g",
                                                  hypothesis="h", preferences="p"))

    def test_render_only_replaces_published_fields_once(self):
        values = {"goal": "{review1}", "preferences": "transparent", "notes": "note",
                  "hypothesis 1": "X", "hypothesis 2": "Y", "review1": "r1", "review 2": "r2"}
        raw = render("ranking_debate", **values)
        self.assertIn("Goal: {review1}", raw)
        self.assertIn("r1", raw)
        self.assertIn("r2", raw)
        self.assertIn("better idea", raw)
        with self.assertRaises(ValueError):
            render("literature", goal="missing required fields")
        self.assertIn("Response {provide reasoning.", render("observation", article="a", hypothesis="b"))
        with self.assertRaises(ValueError):
            render("../secrets")

    def test_receipt_must_include_paper_text_after_interpolation(self):
        from crux.prompts import verify_render
        text = render("out_of_box",goal="G",hypotheses="H",preferences="P")
        prompt = "Published task\n"+text+"\n\nExecution contract\nReturn one proposal."
        self.assertTrue(verify_render("out_of_box",prompt,catalog()))
        self.assertFalse(verify_render("out_of_box",prompt.replace("CORE","EDITED"),catalog()))
