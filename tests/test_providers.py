import unittest
from crux.providers import Call, ProviderError, decode_response, openai_body, schema, check


class StructuredCalls(unittest.TestCase):
    def setUp(self):
        self.call = Call("screen", "read only", schema(verdict=("pass", "reject"),
                                                        reasons=[str]), 320)
        self.response = {
            "model": "gpt-6.1-terra", "id": "resp_1", "status": "completed",
            "usage": {"input_tokens": 105, "output_tokens": 28, "total_tokens": 133},
            "output": [{"type": "reasoning"}, {"type": "message", "role": "assistant",
                        "status": "completed", "content": [{"type": "output_text",
                        "text": '{"verdict":"pass","reasons":["coherent"]}'}]}],
        }

    def test_platform_contract_and_private_reasoning(self):
        body = openai_body(self.call)
        self.assertEqual(body["model"], "gpt-6.1-terra")
        self.assertFalse(body["store"])
        self.assertTrue(body["text"]["format"]["strict"])
        self.assertNotIn("tools", body)
        reply = decode_response(self.response, self.call)
        self.assertEqual(reply.answer["verdict"], "pass")
        self.assertEqual(reply.usage["total_tokens"], 133)
        self.assertNotIn("reasoning", str(reply.answer))

    def test_incomplete_refusal_and_nonconforming_responses_are_not_results(self):
        for fragment in ({"status": "incomplete"}, {"output": []},
                         {"output": [{"type": "function_call"}] + self.response["output"]},
                         {"output": [{"type": "message", "role": "assistant",
                                      "content": [{"type": "refusal"}]}]}):
            with self.assertRaises(ProviderError):
                decode_response({**self.response, **fragment}, self.call)
        for bad in ({}, {"verdict": "pass", "reasons": [], "extra": 1},
                    {"verdict": "x", "reasons": []}, {"verdict": "pass", "reasons": [0]}):
            with self.assertRaises(ValueError):
                check(self.call.schema, bad)

    def test_unrequested_model_is_not_silently_accepted(self):
        with self.assertRaises(ProviderError) as mismatch:
            decode_response({**self.response,"model":"different"},self.call)
        self.assertEqual(mismatch.exception.category, "model_mismatch")
        self.assertEqual(mismatch.exception.usage["total_tokens"],133)
