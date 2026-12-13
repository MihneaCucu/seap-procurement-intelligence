from io import BytesIO
import json
import unittest
from unittest.mock import patch
from urllib.error import URLError

from rag.answer import Fact
from rag.openai_selector import OpenAIFactSelector


class OpenAIFactSelectorTests(unittest.TestCase):
    def setUp(self):
        self.selector = OpenAIFactSelector(api_key="test-key", model="test-model")
        self.fact = Fact("DA123.sale_unit_price", "DA123 — 12,20 RON/top.", ("DA123.sicap",))

    @patch("rag.openai_selector.urlopen")
    def test_reads_structured_output(self, urlopen):
        selection = json.dumps({"fact_ids": [self.fact.id]})
        urlopen.return_value = BytesIO(json.dumps({
            "status": "completed",
            "output": [
                {"type": "reasoning"},
                {"type": "message", "content": [{"type": "output_text", "text": selection}]},
            ],
        }).encode())

        self.assertEqual(self.selector("Cât a costat un top?", (self.fact,)), [self.fact.id])
        request = urlopen.call_args.args[0]
        body = json.loads(request.data)
        self.assertEqual(request.full_url, "https://api.openai.com/v1/responses")
        self.assertEqual(body["model"], "test-model")
        self.assertFalse(body["store"])
        self.assertTrue(body["text"]["format"]["strict"])
        self.assertEqual(json.loads(body["input"])["facts"], [{"id": self.fact.id, "text": self.fact.text}])

    @patch("rag.openai_selector.urlopen", side_effect=URLError("test timeout"))
    def test_wraps_transport_error_for_local_fallback(self, urlopen):
        with self.assertRaises(RuntimeError):
            self.selector("Cât a costat un top?", (self.fact,))


if __name__ == "__main__":
    unittest.main()
