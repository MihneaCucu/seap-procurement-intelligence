from io import BytesIO
import json
from unittest import TestCase
from unittest.mock import patch

from rag.answer import Fact
from rag.ollama_selector import OllamaFactSelector


class OllamaFactSelectorTests(TestCase):
    def setUp(self):
        self.selector = OllamaFactSelector(model="test-model", port=11435, cpu_only=True)
        self.facts = (Fact("DA123.sale_unit_price", "DA123 — 12,20 RON/top.", ("DA123.sicap",)),)

    @patch("rag.ollama_selector.HTTPConnection")
    def test_requests_constrained_fact_choices_on_loopback(self, connection):
        client = connection.return_value
        response = client.getresponse.return_value.__enter__.return_value
        response.status = 200
        response.read.side_effect = BytesIO(json.dumps({
            "done": True,
            "done_reason": "stop",
            "message": {"content": '{"choices":["1"]}'},
        }).encode()).read

        self.assertEqual(self.selector("Cât a costat un top?", self.facts), ["DA123.sale_unit_price"])
        connection.assert_called_once_with("127.0.0.1", 11435, timeout=30)
        method, endpoint, data, _ = client.request.call_args.args
        self.assertEqual((method, endpoint), ("POST", "/api/chat"))
        payload = json.loads(data)
        self.assertEqual(payload["options"]["num_gpu"], 0)
        self.assertFalse(payload["stream"])
        self.assertEqual(payload["format"]["properties"]["choices"]["items"]["enum"], ["1"])
        client.close.assert_called_once()

    @patch("rag.ollama_selector.HTTPConnection")
    def test_unavailable_runtime_raises_for_the_local_fallback(self, connection):
        client = connection.return_value
        client.request.side_effect = ConnectionRefusedError()

        with self.assertRaises(RuntimeError):
            self.selector("Cât a costat un top?", self.facts)
        client.close.assert_called_once()

    @patch("rag.ollama_selector.HTTPConnection")
    def test_rejects_unknown_alias_from_model(self, connection):
        response = connection.return_value.getresponse.return_value.__enter__.return_value
        response.status = 200
        response.read.side_effect = BytesIO(json.dumps({
            "done": True,
            "message": {"content": '{"choices":["2"]}'},
        }).encode()).read

        with self.assertRaises(RuntimeError):
            self.selector("Cât a costat un top?", self.facts)

    @patch("rag.ollama_selector.HTTPConnection")
    def test_single_price_extremum_constrains_generation_and_rejects_repeated_choices(self, connection):
        facts = (Fact("comparison.unit_price", "Minimum", ("source",)),) + tuple(
            Fact(f"DA{i}.sale_unit_price", str(i), (f"DA{i}.sicap",)) for i in range(5)
        )
        client = connection.return_value
        response = client.getresponse.return_value.__enter__.return_value
        response.status = 200
        response.read.return_value = json.dumps({
            "done": True, "message": {"content": '{"choices":["1","1"]}'}
        }).encode()
        with self.assertRaises(RuntimeError):
            self.selector("Cel mai mic preț pe top?", facts)
        payload = json.loads(client.request.call_args.args[2])
        self.assertEqual(payload["format"]["properties"]["choices"]["maxItems"], 1)
        self.assertIn("exactly one", payload["messages"][0]["content"])
