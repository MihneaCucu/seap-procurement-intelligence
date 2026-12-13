"""Synthetic, independent buyer and price cases. No market estimates."""
from copy import deepcopy
from decimal import Decimal
from random import Random
import unittest
from unittest.mock import Mock

from rag.answer import answer_question


def purchase(number, buyer=None):
    ref = f"DA{81000000 + number}"
    price = Decimal("10.50") + Decimal(number) / 100
    return dict(
        procurement_reference=ref, authority_name=buyer or f"Liceul Teoretic Exemplu {number}",
        currency="RON", quantity="13", unit="top", sale_unit_price=str(price),
        paper_size="A4", grammage_gsm=80, sheets_per_ream=500, amount_total=str(13 * price),
        evidence=[
            dict(id=ref+".total", kind="seap_export", url="https://example.org/export",
                 source_sheet="Sheet1", source_row_number=number, fields=["amount_total", "currency"]),
            dict(id=ref+".price", kind="sicap_page", url="https://example.org/offer/"+ref,
                 fields=["quantity", "unit", "currency", "sale_unit_price",
                         "paper_size", "grammage_gsm", "sheets_per_ream"]),
        ],
    )


class UnseenAnswers(unittest.TestCase):
    def test_exact_names_limit_rows_and_citations(self):
        for name in ("Școala Gimnazială 2020", "Liceul Teoretic Brașov", "Centrul pentru Studii 5",
                     "Institutul Regional din Gorj", "Autoritatea Exemplu (Sediul 2)"):
            for prefix in ("pentru", "la"):
                with self.subTest(name=name, prefix=prefix):
                    cards = [purchase(1, name), purchase(2, name + " Sud"), purchase(3, name)]
                    response = answer_question(f"Care este totalul {prefix} {name.lower()}?", cards)
                    self.assertEqual(response.status, "ok")
                    self.assertEqual([r.procurement_reference for r in response.rows], ["DA81000001", "DA81000003"])
                    self.assertEqual({e.id for e in response.evidence}, {
                        "DA81000001.total", "DA81000001.price", "DA81000003.total", "DA81000003.price",
                    })
                    self.assertEqual([f.evidence_ids for f in response.highlights],
                                     [("DA81000001.total",), ("DA81000003.total",)])

    def test_unknown_buyer_and_conflicting_reference_do_not_expose_other_rows(self):
        cards = [purchase(1, "Primăria Orașului Nou"), purchase(2)]
        for question in ("Totalul pentru Liceul Teoretic Brașov?", "Totalul la Atlas Regional Unit 2?",
                         "Totalul pentru Atlas Regional Unit 2?", "Totalul în DA81000002 la Primăria Orașului Nou?",
                         "Totalul pentru Liceul Teoretic Exemplu 2 și Bacău?"):
            with self.subTest(question=question):
                response = answer_question(question, cards)
                self.assertIn(response.status, ("no_match", "needs_clarification"))
                self.assertFalse(response.rows or response.facts or response.evidence)

    def test_generic_directorate_cannot_default_to_gorj(self):
        cards = [purchase(1, "DGASPC Gorj"), purchase(2, "DGASPC Dolj")]
        response = answer_question("Care e prețul pe top la DGASPC?", cards)
        self.assertEqual(response.status, "needs_clarification")
        self.assertFalse(response.rows)
        exact = answer_question("Care e prețul pe top la DGASPC Dolj?", cards)
        self.assertEqual([r.procurement_reference for r in exact.rows], ["DA81000002"])

    def test_price_extremes_cite_every_purchase_and_are_order_independent(self):
        for count in (5, 10, 20):
            cards = [purchase(i) for i in range(1, count+1)]
            for seed in range(4):
                Random(seed).shuffle(cards)
                for adjective, winner in (("mic", 1), ("mare", count)):
                    with self.subTest(count=count, seed=seed, adjective=adjective):
                        result = answer_question(f"Care e cel mai {adjective} preț pe top?", cards)
                        self.assertEqual(result.status, "ok")
                        fact = result.highlights[0]
                        self.assertTrue(fact.text.startswith(f"DA{81000000 + winner} "))
                        self.assertIn(f"10,{50+winner} RON/top", fact.text)
                        self.assertEqual(set(fact.evidence_ids), {c["evidence"][1]["id"] for c in cards})
                        self.assertEqual(len(result.rows), count)
                        self.assertEqual(len(result.evidence), 2*count)

    def test_tied_prices_are_stable_across_order(self):
        cards = [purchase(i) for i in range(1, 6)]
        cards[-1].update(sale_unit_price="10.51", amount_total="136.63")
        text = [answer_question("Cel mai mic preț pe top?", order).highlights[0].text
                for order in (cards, cards[::-1])]
        self.assertEqual(text[0], text[1])
        self.assertIn("10,51 RON/top", text[0])
        self.assertIn("egalitate", text[0])
        self.assertIn("DA81000001, DA81000005", text[0])

    def test_one_unusable_purchase_blocks_a_winner(self):
        for field, value in (("sale_unit_price", None), ("amount_total", "1.00"), ("sheets_per_ream", 250),
                             ("grammage_gsm", 75), ("unit", "cutie"), ("currency", "EUR")):
            with self.subTest(field=field):
                cards = [purchase(i) for i in range(1, 21)]
                cards[-1][field] = value
                result = answer_question("Cel mai mic preț pe top?", cards, select_facts=Mock(side_effect=AssertionError))
                self.assertIn(result.status, ("insufficient_evidence", "needs_clarification"))
                self.assertFalse(result.highlights)

    def test_model_failure_preserves_facts_and_does_not_mutate_inputs(self):
        cards = [purchase(i) for i in range(1, 21)]
        original = deepcopy(cards)
        q = "Cine a plătit mai puțin pe top?"
        expected = answer_question(q, cards)
        for selector in (Mock(side_effect=TimeoutError), Mock(return_value=["DA999.fake"]),
                         Mock(return_value=["comparison.unit_price"] * 2)):
            result = answer_question(q, cards, select_facts=selector)
            self.assertEqual(result.status, "model_unavailable")
            self.assertEqual((result.rows, result.highlights, result.evidence, result.facts),
                             (expected.rows, expected.highlights, expected.evidence, expected.facts))
            self.assertEqual(cards, original)

    def test_average_is_not_a_lookup(self):
        for metric in ("prețul mediu pe top", "valoarea totală medie", "prețul median pe top"):
            result = answer_question(f"Care e {metric}?", [purchase(1), purchase(2)])
            self.assertEqual(result.status, "needs_clarification")
            self.assertFalse(result.facts)

    def test_multi_price_selector_receives_only_relevant_evidence(self):
        cards = [purchase(i) for i in range(1, 21)]
        selector = Mock(return_value=["comparison.unit_price"])
        result = answer_question("Care e cel mai mic preț pe top?", cards, select_facts=selector)
        offered = selector.call_args.args[1]
        self.assertEqual(len(offered), 21)
        self.assertEqual(offered[0].id, "comparison.unit_price")
        self.assertTrue(all(f.id.endswith(".sale_unit_price") for f in offered[1:]))
        self.assertEqual(result.status, "ok")
        self.assertEqual(len(result.facts), 61)
        self.assertEqual(len(result.evidence), 40)

    def test_homonyms_require_a_reference_when_identifiers_disagree(self):
        name = "Unitatea de Asistență Medico Socială"
        cards = [purchase(1, name), purchase(2, name)]
        cards[0]["authority_id"] = "org-a"
        for other in ("org-b", None):
            cards[1]["authority_id"] = other
            for records in (cards, cards[::-1]):
                result = answer_question(f"Care este totalul pentru {name}?", records)
                self.assertEqual(result.status, "needs_clarification")
                self.assertFalse(result.rows or result.facts or result.evidence)
                single = answer_question(f"Totalul în DA81000001 pentru {name}?", records)
                self.assertEqual(single.status, "ok")
                self.assertEqual([r.procurement_reference for r in single.rows], ["DA81000001"])
        cards[1]["authority_id"] = "org-a"
        result = answer_question(f"Care este totalul pentru {name}?", cards)
        self.assertEqual(result.status, "ok")
        self.assertEqual(len(result.rows), 2)
