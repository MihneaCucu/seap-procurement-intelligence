"""The three demo cases the app must reproduce, through the same call the app uses."""

from decimal import Decimal
import importlib.util
from pathlib import Path
import unittest

from rag.pipeline import ask


COMPARE = "Care a avut prețul mai mic pe top între DA40892403 și DA40953191?"
MISSING = "Cât a costat DA40737840 pe top?"
NOTHING = "Cât au costat tonerele la Brașov?"


class PipelineTest(unittest.TestCase):
    def test_comparison_finds_both_cards_and_the_025_difference(self):
        answer = ask(COMPARE).answer
        self.assertEqual(answer.status, "ok")
        self.assertEqual(answer.highlights[0].id, "comparison.unit_price")
        prices = {row.procurement_reference: row.sale_unit_price for row in answer.rows}
        self.assertEqual(prices, {"DA40892403": Decimal("11.95"), "DA40953191": Decimal("12.20")})
        self.assertEqual(prices["DA40953191"] - prices["DA40892403"], Decimal("0.25"))
        self.assertEqual({e.id for e in answer.evidence}, {
            "DA40892403.export", "DA40892403.sicap", "DA40953191.export", "DA40953191.sicap"})

    def test_missing_unit_price_keeps_the_published_total(self):
        answer = ask(MISSING).answer
        self.assertEqual(answer.status, "insufficient_evidence")
        (row,) = answer.rows
        self.assertEqual(row.amount_total, Decimal("800.50"))
        self.assertIsNone(row.sale_unit_price)
        self.assertIsNone(row.quantity)
        self.assertIn("preț de vânzare", answer.explanation)

    def test_unrelated_product_returns_no_cards(self):
        result = ask(NOTHING)
        self.assertEqual(result.retrieval.hits, ())
        self.assertEqual(result.answer.status, "no_match")
        self.assertEqual(result.answer.rows, ())

    def test_failing_model_keeps_the_verified_table_and_sources(self):
        def broken(question, facts):
            raise ConnectionError("Ollama is not running")

        local = ask(COMPARE).answer
        answer = ask(COMPARE, select_facts=broken).answer
        self.assertEqual(answer.status, "model_unavailable")
        self.assertEqual(answer.rows, local.rows)
        self.assertEqual(answer.evidence, local.evidence)

    def test_unknown_source_id_from_the_model_is_rejected(self):
        answer = ask(COMPARE, select_facts=lambda question, facts: ["DA99999999.sicap"]).answer
        self.assertEqual(answer.status, "model_unavailable")
        self.assertEqual(answer.rows, ask(COMPARE).answer.rows)


@unittest.skipUnless(importlib.util.find_spec("streamlit"), "streamlit is not installed")
class AppTest(unittest.TestCase):
    APP = str(Path(__file__).resolve().parents[1] / "app.py")

    def run_question(self, question):
        from streamlit.testing.v1 import AppTest as Runner

        app = Runner.from_file(self.APP, default_timeout=30).run()
        app.text_input(key="question").input(question)
        app.button[-1].click().run()  # the form's submit button
        self.assertFalse(app.exception)
        return app

    def test_comparison_shows_status_table_and_sources(self):
        app = self.run_question(COMPARE)
        self.assertIn("Răspuns verificat", app.success[0].value)
        self.assertEqual(len(app.dataframe[0].value), 2)
        self.assertIn("Surse (4)", [header.value for header in app.subheader])

    def test_missing_and_empty_cases_render(self):
        self.assertIn("Dovezi insuficiente", self.run_question(MISSING).warning[0].value)
        self.assertIn("Fără rezultate", self.run_question(NOTHING).info[0].value)


if __name__ == "__main__":
    unittest.main()
