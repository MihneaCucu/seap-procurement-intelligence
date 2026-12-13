"""Public two-argument API, using the three reviewed demo records."""

from decimal import Decimal
from io import BytesIO
import json
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from rag.answer import answer_question
from rag.ollama_selector import OllamaFactSelector


DEMO = "Care a avut prețul mai mic pe top și ce explică diferența dintre totaluri?"
FIXTURES = Path(__file__).parent


class AnswerContractTests(unittest.TestCase):
    def setUp(self):
        self.pair = [json.loads(line) for line in
                     (FIXTURES / "a4_pilot.jsonl").read_text(encoding="utf-8").splitlines()]
        self.partial = json.loads((FIXTURES / "a4_export_only.jsonl").read_text(encoding="utf-8"))

    def test_numeric_comparison(self):
        for question in (DEMO, "Cine a plătit mai puțin pe top?"):
            with self.subTest(question=question):
                answer = answer_question(question, self.pair[::-1])
                self.assertEqual(answer.status, "ok")
                first = answer.highlights[0]
                self.assertEqual(first.id, "comparison.unit_price")
                self.assertTrue(first.text.startswith("DA40892403 "))
                self.assertIn("0,25 RON/top", first.text)
                self.assertEqual(set(first.evidence_ids), {"DA40892403.sicap", "DA40953191.sicap"})
                urls = {e.id: e.url for e in answer.evidence}
                self.assertTrue(urls["DA40892403.sicap"].endswith("/122694841"))
                self.assertTrue(urls["DA40953191.sicap"].endswith("/122760109"))
                self.assertIn("80 de ori", answer.highlights[1].text)

    def test_numeric_sale_price(self):
        result = answer_question("Cât a costat un top în DA 40892403?", self.pair)
        self.assertEqual(result.status, "ok")
        self.assertEqual(len(result.rows), 1)
        self.assertEqual(result.rows[0].sale_unit_price, Decimal("11.95"))
        self.assertIn("11,95 RON/top", result.highlights[0].text)
        self.assertEqual(result.highlights[0].evidence_ids, ("DA40892403.sicap",))

    def test_numeric_total(self):
        result = answer_question("Arată calculul totalului pentru da40953191.", self.pair)
        self.assertEqual(result.status, "ok")
        self.assertIn("25 top × 12,20 RON/top = 305 RON", result.highlights[0].text)
        self.assertEqual(set(result.highlights[0].evidence_ids), {"DA40953191.sicap", "DA40953191.export"})

    def test_missing_unit_price(self):
        result = answer_question("Cât a costat un top în DA40737840?", [*self.pair, self.partial])
        self.assertEqual(result.status, "insufficient_evidence")
        self.assertIn("cantitatea", result.explanation)
        self.assertIn("preț", result.explanation)
        self.assertEqual(result.rows[0].amount_total, Decimal("800.50"))
        self.assertIsNone(result.rows[0].quantity)
        self.assertIsNone(result.rows[0].sale_unit_price)
        self.assertEqual([e.id for e in result.evidence], ["DA40737840.export"])

    def test_mismatched_weight(self):
        result = answer_question("Cât a costat un top A4 de 75 g/m² în DA40892403?", self.pair)
        self.assertEqual(result.status, "needs_clarification")
        self.assertIn("specificațiilor", result.explanation)
        self.assertFalse(result.highlights)

    def test_missing_tax_basis(self):
        result = answer_question("Prețul pe top din DA40953191 include TVA?", self.pair)
        self.assertEqual(result.status, "insufficient_evidence")
        self.assertIn("TVA", result.explanation)
        self.assertFalse(result.highlights)

    def test_incompatible_requests_skip_model(self):
        selector = Mock(side_effect=AssertionError("unexpected call"))
        for question in ("Cât a costat un top în euro?", "Cât costă o coală în lei/coală?",
                         "Prețul pe top pentru A3?", "Ce preț pe top la 250 coli/top?"):
            with self.subTest(question=question):
                result = answer_question(question, self.pair, select_facts=selector)
                self.assertEqual(result.status, "needs_clarification")
                self.assertFalse(result.highlights)
        selector.assert_not_called()

    def test_mismatched_record_unit_or_currency(self):
        for field, value in (("unit", "bax"), ("currency", "EUR")):
            with self.subTest(field=field):
                result = answer_question("Cât a costat un top?", [{**self.pair[0], field: value}])
                self.assertEqual(result.status, "needs_clarification")
                self.assertFalse(result.highlights)

    def test_inconsistent_price_is_not_highlighted(self):
        card = {**self.pair[0], "sale_unit_price": "12.20"}
        result = answer_question("Cât a costat un top în DA40892403?", [card])
        self.assertEqual(result.status, "insufficient_evidence")
        self.assertIn("nu concordă", result.explanation)
        self.assertFalse(result.highlights)

    def test_missing_reference(self):
        answer = answer_question("Compară DA-00000000 cu DA40953191 pe top.", self.pair)
        self.assertEqual(answer.status, "no_match")
        self.assertIn("DA00000000", answer.explanation)
        self.assertFalse(answer.rows)

    def test_quantity_ratio_uses_both_quantity_sources(self):
        question = "De câte ori mai multe topuri a avut comanda mare?"
        result = answer_question(question, self.pair)
        self.assertEqual(result.status, "ok")
        self.assertEqual(result.highlights[0].id, "comparison.quantity")
        self.assertIn("80 de ori", result.highlights[0].text)
        self.assertEqual(set(result.highlights[0].evidence_ids), {"DA40892403.sicap", "DA40953191.sicap"})
        missing = answer_question(question, [self.pair[0], self.partial])
        self.assertEqual(missing.status, "insufficient_evidence")
        self.assertFalse(missing.highlights)

    def test_export_provenance(self):
        result = answer_question("Care sunt valorile totale?", self.pair)
        self.assertEqual([(e.source_sheet, e.source_row_number) for e in result.evidence
                          if e.kind == "seap_export"], [("Sheet1", 148536), ("Sheet1", 570117)])
        self.assertEqual(result.rows[1].catalog_unit_price, Decimal("12.20"))

    def assert_fallback(self, selector):
        local = answer_question(DEMO, self.pair)
        fallback = answer_question(DEMO, self.pair, select_facts=selector)
        self.assertEqual(fallback.status, "model_unavailable")
        self.assertEqual(fallback.rows, local.rows)
        self.assertEqual(fallback.evidence, local.evidence)
        self.assertEqual(fallback.facts, local.facts)
        self.assertEqual(fallback.highlights, local.highlights)

    def test_unknown_source(self):
        self.assert_fallback(lambda *_: ["DA00000000.sicap"])

    @patch("rag.ollama_selector.HTTPConnection")
    def test_invented_price_alongside_valid_id(self, connection):
        response = connection.return_value.getresponse.return_value.__enter__.return_value
        response.status = 200
        response.read.side_effect = BytesIO(json.dumps({
            "done": True, "message": {"content": '{"choices":["1"],"price":1.99}'}
        }).encode()).read
        self.assert_fallback(OllamaFactSelector())

    def test_timeout(self):
        self.assert_fallback(Mock(side_effect=TimeoutError()))
