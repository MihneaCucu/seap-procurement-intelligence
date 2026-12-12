from copy import deepcopy
from decimal import Decimal
import json
from pathlib import Path
import unittest

from rag.answer import answer_question


QUESTION = "Care achiziție are prețul de vânzare mai mic pe top?"


class AnswerTests(unittest.TestCase):
    def setUp(self):
        path = Path(__file__).with_name("a4_pilot.jsonl")
        self.cards = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]

    def test_compare_verified_a4_fixtures(self):
        result = answer_question(QUESTION, self.cards, intent="compare")

        self.assertEqual(result.status, "ok")
        first, second = result.rows
        self.assertEqual(first.amount_total, Decimal("23900"))
        self.assertEqual(first.sale_unit_price, Decimal("11.95"))
        self.assertEqual(first.catalog_unit_price, Decimal("12.20"))
        self.assertEqual(second.amount_total, Decimal("305"))
        self.assertEqual(second.sale_unit_price, Decimal("12.20"))
        facts = {fact.id: fact for fact in result.facts}
        comparison = facts["comparison.unit_price"]
        self.assertIn("DA40892403", comparison.text)
        self.assertIn("0,25 RON/top", comparison.text)
        self.assertIn("80 de ori", facts["comparison.quantity"].text)
        self.assertEqual(set(comparison.evidence_ids), {"DA40892403.sicap", "DA40953191.sicap"})
        self.assertIn("DA40892403.export", facts["DA40892403.amount_total"].evidence_ids)
        cited = {source_id for fact in result.facts for source_id in fact.evidence_ids}
        self.assertEqual(cited, {source.id for source in result.evidence})

    def test_export_only_preserves_total_and_does_not_infer_unit_price(self):
        card = self.cards[0]
        card["evidence"] = card["evidence"][:1]

        result = answer_question("Cât a costat un top?", [card], intent="unit_price")

        self.assertEqual(result.status, "insufficient_evidence")
        self.assertEqual(result.rows[0].amount_total, Decimal("23900"))
        self.assertIsNone(result.rows[0].quantity)
        self.assertIsNone(result.rows[0].sale_unit_price)
        self.assertEqual([fact.id for fact in result.facts], ["DA40892403.amount_total"])
        self.assertEqual(answer_question(QUESTION, self.cards, intent="compare").status, "insufficient_evidence")

    def test_real_export_only_fixture_has_total_without_unit_price(self):
        path = Path(__file__).with_name("a4_export_only.jsonl")
        card = json.loads(path.read_text(encoding="utf-8"))

        result = answer_question("Cât a costat un top în DA40737840?", [card], intent="auto")

        self.assertEqual(result.status, "insufficient_evidence")
        self.assertEqual(result.rows[0].amount_total, Decimal("800.50"))
        self.assertIsNone(result.rows[0].quantity)
        self.assertIsNone(result.rows[0].sale_unit_price)
        self.assertEqual([fact.id for fact in result.facts], ["DA40737840.amount_total"])
        self.assertIn("rândul 2394", result.evidence[0].excerpt)
        self.assertEqual(result.evidence[0].source_sheet, "Sheet1")
        self.assertEqual(result.evidence[0].source_row_number, 2394)

    def test_incompatible_or_inconsistent_fixtures_cannot_win(self):
        for field, value, status in (
            ("unit", "bax", "needs_clarification"),
            ("grammage_gsm", 75, "needs_clarification"),
            ("sale_unit_price", "11.94", "insufficient_evidence"),
        ):
            with self.subTest(field=field):
                cards = deepcopy(self.cards)
                cards[0][field] = value
                result = answer_question(QUESTION, cards, intent="compare")
                self.assertEqual(result.status, status)
                self.assertFalse(any(fact.id.startswith("comparison.") for fact in result.facts))

    def test_no_match_does_not_call_model(self):
        def selector(*_):
            self.fail("Modelul nu trebuie apelat fără fișe.")

        result = answer_question("Caut DA00000000.", [], select_facts=selector)
        self.assertEqual(result.status, "no_match")

    def test_auto_routes_demo_and_explains_both_totals(self):
        result = answer_question(
            "Care a avut pretul mai mic pe top si ce explica diferenta dintre totaluri?",
            self.cards,
            intent="auto",
        )

        self.assertEqual(result.status, "ok")
        self.assertEqual(result.highlights[0].id, "comparison.unit_price")
        self.assertIn("0,25 RON/top", result.highlights[0].text)
        facts = {fact.id: fact for fact in result.highlights}
        breakdown = facts["comparison.DA40892403.total"]
        self.assertIn("2000 top × 11,95 RON/top = 23900 RON", breakdown.text)
        self.assertEqual(set(breakdown.evidence_ids), {"DA40892403.sicap", "DA40892403.export"})

    def test_auto_lookup_foregrounds_only_requested_field_and_reference(self):
        for question, field in (
            ("Cât a costat un top în da40892403?", "sale_unit_price"),
            ("Care este prețul de catalog pe top în DA40892403?", "catalog_unit_price"),
            ("Care e valoarea totală din DA40892403?", "amount_total"),
            ("Câte topuri a cumpărat DA40892403?", "quantity"),
        ):
            with self.subTest(question=question):
                result = answer_question(question, self.cards, intent="auto")
                self.assertEqual(result.status, "ok")
                self.assertEqual([fact.id for fact in result.highlights], [f"DA40892403.{field}"])
                self.assertEqual([row.procurement_reference for row in result.rows], ["DA40892403"])

        export = next(source for source in result.evidence if source.id == "DA40892403.export")
        self.assertEqual(export.kind, "seap_export")
        self.assertIn("T3 2026", export.excerpt)
        self.assertTrue(export.resource_id)

    def test_comparison_respects_explicit_paper_spec_even_with_matching_retrieved_cards(self):
        for spec in ("A3", "A4 de 75 g/m²", "A4 cu 250 coli/top"):
            with self.subTest(spec=spec):
                result = answer_question(f"Compară prețul pe top pentru hârtie {spec}.", self.cards, intent="auto")
                self.assertEqual(result.status, "needs_clarification")
                self.assertIn("specificațiilor cerute", result.explanation)
                self.assertFalse(result.highlights)

        result = answer_question(
            "Compară prețul pe top pentru A4 de 80 g/m² cu 500 de coli pe top.", self.cards, intent="auto"
        )
        self.assertEqual(result.status, "ok")
        self.assertEqual(result.highlights[0].id, "comparison.unit_price")

    def test_automatic_intent_ignores_fields_excluded_by_the_question(self):
        for question, fact in (
            ("Ignoră prețul unitar. Câte topuri include DA40953191?", "DA40953191.quantity"),
            ("Ce sumă totală s-a plătit pentru DA40953191, nu prețul pe top?", "DA40953191.amount_total"),
            ("Cât a costat fiecare top în DA40953191?", "DA40953191.sale_unit_price"),
            ("Pentru DA40892403, care este prețul unitar, chiar dacă în catalog era altul?",
             "DA40892403.sale_unit_price"),
        ):
            with self.subTest(question=question):
                result = answer_question(question, self.cards, intent="auto")
                self.assertEqual(result.status, "ok")
                self.assertEqual(result.highlights[0].id, fact)

    def test_rejects_malformed_evidence_fields_instead_of_treating_text_as_field_names(self):
        self.cards[0]["evidence"][0]["fields"] = "amount_total"

        with self.assertRaisesRegex(ValueError, "listă de nume"):
            answer_question("Care e totalul?", self.cards)

    def test_explains_the_total_for_one_record_and_refuses_inconsistent_arithmetic(self):
        question = "Arată calculul cantitate × preț pentru totalul DA40953191."
        ok = answer_question(question, self.cards, intent="auto")

        self.assertEqual(ok.status, "ok")
        self.assertEqual(ok.highlights[0].id, "comparison.DA40953191.total")
        self.assertIn("25 top × 12,20 RON/top = 305 RON", ok.highlights[0].text)

        self.cards[1]["amount_total"] = "303"
        inconsistent = answer_question(question, self.cards, intent="auto")
        self.assertEqual(inconsistent.status, "insufficient_evidence")
        self.assertIsNone(inconsistent.rows[0].amount_total)
        self.assertNotIn("DA40953191.amount_total", [f.id for f in inconsistent.facts])
        self.assertFalse(inconsistent.highlights)

    def test_single_value_uses_only_requested_fact_without_needing_model(self):
        def selector(*_):
            self.fail("Modelul nu trebuie apelat pentru un câmp identificat explicit.")

        answer = answer_question(
            "Prețul de catalog din DA40892403?", self.cards, intent="auto", select_facts=selector
        )
        self.assertEqual(answer.status, "ok")
        self.assertEqual([fact.id for fact in answer.highlights], ["DA40892403.catalog_unit_price"])

    def test_model_cannot_promote_catalog_price_in_sale_comparison(self):
        def selector(_, candidates):
            ids = {fact.id for fact in candidates}
            self.assertNotIn("DA40892403.catalog_unit_price", ids)
            return ["comparison.unit_price"]

        answer = answer_question(
            "Care a avut prețul de vânzare pe top mai mic?", self.cards, intent="auto", select_facts=selector
        )
        self.assertEqual(answer.status, "ok")
        self.assertNotIn("DA40892403.catalog_unit_price", {fact.id for fact in answer.highlights})
        self.assertIn("DA40892403.catalog_unit_price", {fact.id for fact in answer.facts})

    def test_explicit_missing_reference_cannot_be_substituted(self):
        result = answer_question(
            "Compară DA00000000 cu DA40892403 la prețul pe top.", self.cards, intent="auto"
        )

        self.assertEqual(result.status, "no_match")
        self.assertIn("DA00000000", result.explanation)
        self.assertFalse(result.rows)

    def test_auto_asks_for_price_basis_and_flags_unverified_vat(self):
        ambiguity = answer_question("Care e mai ieftin?", self.cards, intent="auto")
        self.assertEqual(ambiguity.status, "needs_clarification")
        self.assertFalse(ambiguity.highlights)
        vat = answer_question("Prețul pe top include TVA?", self.cards, intent="auto")
        self.assertEqual(vat.status, "insufficient_evidence")
        self.assertIn("nu confirmă regimul TVA", vat.explanation)
        self.assertFalse(vat.highlights)

    def test_selection_reorders_known_facts_and_preserves_numbers(self):
        def selector(question, facts):
            self.assertEqual(question, QUESTION)
            self.assertIn("DA40953191.amount_total", {fact.id for fact in facts})
            return ["DA40953191.amount_total"]

        result = answer_question(QUESTION, self.cards, intent="lookup", select_facts=selector)
        local = answer_question(QUESTION, self.cards, intent="lookup")
        self.assertEqual(result.status, "ok")
        self.assertEqual(result.facts[0].id, "DA40953191.amount_total")
        self.assertEqual(set(result.facts), set(local.facts))
        self.assertEqual(result.rows, local.rows)

    def test_invalid_or_unavailable_model_keeps_local_result(self):
        def unavailable(*_):
            raise RuntimeError("timeout")

        def fabricated(*_):
            return ["DA40892403.amount_total", "25.000 RON [source inconnue]"]

        local = answer_question(QUESTION, self.cards, intent="compare")
        for selector in (unavailable, fabricated):
            with self.subTest(selector=selector.__name__):
                result = answer_question(QUESTION, self.cards, intent="compare", select_facts=selector)
                self.assertEqual(result.status, "model_unavailable")
                self.assertEqual(result.facts, local.facts)
                self.assertEqual(result.rows, local.rows)
                self.assertEqual(result.evidence, local.evidence)


if __name__ == "__main__":
    unittest.main()
