"""Regression cases for the public answer contract on the three A4 records."""

from decimal import Decimal
import json
from pathlib import Path
import unittest
from unittest.mock import Mock

from rag.answer import answer_question


class ReviewTests(unittest.TestCase):
    def setUp(self):
        path = Path(__file__).parent
        self.a, self.b = [json.loads(line) for line in (path / "a4_pilot.jsonl").read_text().splitlines()]
        self.partial = json.loads((path / "a4_export_only.jsonl").read_text())
        self.unexpected_model = Mock(side_effect=AssertionError("Model should not be called"))

    def test_incomplete_sale_paraphrases(self):
        for question in ("Cât a costat topul în DA40737840?", "Care e prețul de vânzare în DA40737840?",
                         "Cat costa un top in DA40737840?", "Prețul topului în DA40737840?"):
            with self.subTest(question=question):
                result = answer_question(question, [self.partial], select_facts=self.unexpected_model)
                self.assertEqual(result.status, "insufficient_evidence")
                self.assertFalse(result.highlights)
                self.assertEqual(result.rows[0].amount_total, Decimal("800.50"))
                self.assertIn("cantitatea", result.explanation)

    def test_unknown_question_is_not_a_lookup(self):
        result = answer_question("Cine este furnizorul din DA40892403?", [self.a],
                                 select_facts=self.unexpected_model)
        self.assertEqual(result.status, "needs_clarification")
        self.assertFalse(result.highlights)

    def test_inconsistent_sale_cannot_escape_through_inventory_or_aggregation(self):
        self.a["sale_unit_price"] = "12.20"
        for question in ("Cât a costat un top?", "Care sunt datele din DA40892403?",
                         "Compară prețurile pe top.", "De câte ori mai multe topuri?"):
            with self.subTest(question=question):
                result = answer_question(question, [self.a, self.b], select_facts=self.unexpected_model)
                self.assertEqual(result.status, "insufficient_evidence")
                self.assertIn("nu concordă", result.explanation)
                self.assertIsNone(result.rows[0].sale_unit_price)
                self.assertIsNone(result.rows[0].quantity)
                self.assertEqual(result.rows[0].amount_total, Decimal("23900"))
                self.assertFalse(result.highlights)
                self.assertNotIn("DA40892403.sale_unit_price", [f.id for f in result.facts])
                for source in result.evidence:
                    if source.id == "DA40892403.sicap":
                        self.assertIsNone(source.excerpt)
                        self.assertTrue(source.fields.isdisjoint({"sale_unit_price", "quantity"}))

    def test_partial_record_does_not_bypass_compatibility_checks(self):
        for change in ({"currency": "EUR"}, {"unit": "bax"}, {"sale_unit_price": "12.20"}):
            with self.subTest(change=change):
                result = answer_question("Cât a costat un top?", [{**self.a, **change}, self.partial])
                self.assertNotEqual(result.status, "ok")
                self.assertFalse(result.highlights)

    def test_swapped_evidence_does_not_support_a_price(self):
        self.a["evidence"][1], self.b["evidence"][1] = self.b["evidence"][1], self.a["evidence"][1]
        for question in ("Preț pe top în DA40892403?", "Compară prețurile pe top."):
            with self.subTest(question=question):
                result = answer_question(question, [self.a, self.b], select_facts=self.unexpected_model)
                self.assertEqual(result.status, "insufficient_evidence")
                self.assertTrue(all(row.sale_unit_price is None for row in result.rows))
                self.assertTrue(all(e.kind == "seap_export" for e in result.evidence))
                self.assertFalse(result.highlights)

    def test_opaque_ids_need_an_explicit_matching_owner(self):
        source = self.a["evidence"][1]
        for key, owner, expected in (("x", None, "insufficient_evidence"),
                                     ("x", "DA40892403", "ok"),
                                     ("DA40892403.sicap", None, "ok"),
                                     ("DA40953191.sicap", "DA40892403", "insufficient_evidence"),
                                     ("DA40892403.sicap", "DA40953191", "insufficient_evidence")):
            with self.subTest(key=key, owner=owner):
                source.update(id=key, procurement_reference=owner)
                result = answer_question("Preț pe top?", [self.a])
                self.assertEqual(result.status, expected)

    def test_highest_price_is_independent_of_card_order(self):
        for question in ("Cine a plătit mai mult pe top?", "Care este prețul de vânzare mai mare pe top?",
                         "Care top e cel mai scump?", "Cine a platit cel mai mult pe top?"):
            for pair in ([self.a, self.b], [self.b, self.a]):
                with self.subTest(question=question, first=pair[0]["procurement_reference"]):
                    result = answer_question(question, pair)
                    self.assertEqual(result.status, "ok")
                    self.assertTrue(result.highlights[0].text.startswith("DA40953191 "))
                    self.assertIn("0,25 RON/top mai mult", result.highlights[0].text)

    def test_equal_high_prices_do_not_claim_a_winner(self):
        self.a.update(sale_unit_price="12.20", amount_total="24400")
        result = answer_question("Cine a plătit mai mult pe top?", [self.a, self.b])
        self.assertIn("egalitate", result.highlights[0].text)
        self.assertIn("mai mare", result.highlights[0].text)

    def test_packaging_does_not_turn_quantity_into_price(self):
        result = answer_question("Câte topuri de 500 de coli pe top a cumpărat spitalul în DA40892403?", [self.a])
        self.assertEqual(result.status, "ok")
        self.assertEqual(result.highlights[0].id, "DA40892403.quantity")
        self.assertIn("2000 top", result.highlights[0].text)

    def test_incompatible_packaging_in_natural_language(self):
        for pack in ("un top de 250 de coli", "topul cu 250 foi", "un top de 250 coli/top"):
            with self.subTest(pack=pack):
                result = answer_question(f"Cât a costat {pack} în DA40892403?", [self.a])
                self.assertEqual(result.status, "needs_clarification")
                self.assertFalse(result.highlights)
                self.assertFalse(result.facts)
                self.assertFalse(result.rows)

    def test_incomplete_breakdown_never_presents_a_partial_calculation(self):
        self.b["quantity"] = None
        for question in ("Care a avut prețul mai mic pe top și ce explică diferența dintre totaluri?",
                         "Arată calculul totalurilor."):
            with self.subTest(question=question):
                result = answer_question(question, [self.a, self.b], select_facts=self.unexpected_model)
                self.assertEqual(result.status, "insufficient_evidence")
                self.assertFalse(result.highlights)
                self.assertFalse(any(f.id.startswith("comparison.") for f in result.facts))
        self.assertEqual(answer_question("Cine a plătit mai puțin pe top?", [self.a, self.b]).status, "ok")

    def test_quantity_difference_requires_both_quantities(self):
        question = "Cu cât diferă cantitățile între cele două achiziții?"
        result = answer_question(question, [self.b, self.a])
        self.assertEqual(result.status, "ok")
        self.assertIn("1975", result.highlights[0].text)
        self.assertEqual(set(result.highlights[0].evidence_ids), {"DA40892403.sicap", "DA40953191.sicap"})
        self.assertEqual(answer_question(question, [self.a, self.partial]).status, "insufficient_evidence")
