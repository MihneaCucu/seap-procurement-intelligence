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

    def test_selection_reorders_known_facts_and_preserves_numbers(self):
        def selector(question, facts):
            self.assertEqual(question, QUESTION)
            self.assertIn("DA40953191.amount_total", {fact.id for fact in facts})
            return ["DA40953191.amount_total"]

        result = answer_question(QUESTION, self.cards, select_facts=selector)
        local = answer_question(QUESTION, self.cards)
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
