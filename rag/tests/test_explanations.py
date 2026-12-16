"""Public A4 examples plus explicitly synthetic arithmetic and provenance checks."""

from dataclasses import replace
from decimal import Decimal
import unittest
from unittest.mock import Mock, patch

from rag.evaluate_generation import CASES, PRICES, TOTALS, evaluate, evaluate_case
from rag.generation import generate_lead
from rag.pipeline import ask


QUESTION = "De ce este totalul din Târgoviște mai mare decât în Gorj?"
PRICE = "DA40892403 are un preț de vânzare cu 0,25 RON/top mai mic decât DA40953191."
REASON = ("DA40892403 are un total mai mare decât DA40953191, "
          "deoarece cantitatea oferită este de 80 de ori mai mare.")
REPLY = {"fact_id": "comparison.unit_price", "text": PRICE, "explanation": REASON}


def synthetic(ref, quantity, price):
    return dict(
        procurement_reference=ref, currency="RON", quantity=str(quantity), unit="top",
        sale_unit_price=price, amount_total=str(Decimal(price) * quantity),
        paper_size="A4", grammage_gsm=80, sheets_per_ream=500,
        evidence=[
            dict(id=ref+".total", kind="seap_export", url="https://example.org/export/"+ref,
                 source_sheet="Sheet1", source_row_number=2, fields=["amount_total", "currency"]),
            dict(id=ref+".price", kind="sicap_page", url="https://example.org/offer/"+ref,
                 fields=["quantity", "unit", "currency", "sale_unit_price",
                         "paper_size", "grammage_gsm", "sheets_per_ream"]),
        ],
    )


class ExplanationsTest(unittest.TestCase):
    def test_separate_provenance_for_price_and_explanation(self):
        provider = Mock(return_value=REPLY)
        result = ask(QUESTION, generate=provider)
        self.assertEqual(result.answer, ask(QUESTION).answer)
        self.assertEqual(result.generation.text, PRICE)
        self.assertEqual(result.generation.explanation, REASON)
        self.assertEqual(set(result.generation.evidence_ids), set(PRICES))
        self.assertEqual(set(result.generation.explanation_sources), set(PRICES + TOTALS))
        self.assertEqual(provider.call_count, 1)
        self.assertEqual(provider.call_args.args[1]["cantitate oferită"], "de 80 de ori mai mare")

    def test_unverified_explanation_is_dropped_without_losing_verified_price(self):
        for bad in (None, 42, REASON.replace("80", "8"), REASON.replace("mare", "mic"),
                    REASON.replace("40892403", "40737840"), REASON + " Inclusiv TVA.",
                    REASON.replace("oferită", "facturată")):
            with self.subTest(bad=bad):
                result = ask(QUESTION, generate=Mock(return_value=dict(REPLY, explanation=bad)))
                self.assertEqual(result.generation.text, PRICE)
                self.assertTrue(result.generation.explanation_expected)
                self.assertFalse(result.generation.explanation or result.generation.explanation_sources)

    def test_explanation_requires_both_export_citations(self):
        answer = ask(QUESTION).answer
        incomplete = replace(answer, evidence=tuple(e for e in answer.evidence if e.id != TOTALS[1]))
        provider = Mock(return_value=REPLY)
        gen = generate_lead(QUESTION, incomplete, provider)
        self.assertNotIn("total mai mare", provider.call_args.args[1])
        self.assertEqual(gen.status, "rejected")

    def test_synthetic_comparison_with_different_ratio_and_reversed_input(self):
        cards = [synthetic("DA90000001", 3, "9.90"), synthetic("DA90000002", 12, "7.20")]
        text = "DA90000002 are un preț de vânzare cu 2,70 RON/top mai mic decât DA90000001."
        explanation = ("DA90000002 are un total mai mare decât DA90000001, "
                       "fiindcă cantitatea oferită este de 4 ori mai mare.")
        for records in (cards, cards[::-1]):
            result = ask("Compară prețul pe top din DA90000001 și DA90000002.", records=records,
                         generate=Mock(return_value=dict(REPLY, text=text, explanation=explanation)))
            self.assertEqual(result.generation.explanation, explanation)
            self.assertEqual(len(result.generation.explanation_sources), 4)

    def test_no_volume_claim_for_inapplicable_comparisons(self):
        for quantity, price in [(12, "11.00"), (3, "7.20"), (10, "7.20"), (6, "1.00")]:
            cards = [synthetic("DA90000001", 3, "9.90"), synthetic("DA90000002", quantity, price)]
            provider = Mock(return_value={})
            ask("Compară prețul pe top din DA90000001 și DA90000002.", records=cards, generate=provider)
            self.assertNotIn("total mai mare", provider.call_args.args[1])

    def test_weighted_price_explicit_population_rounding_and_missing_data(self):
        question = "Ce preț mediu ponderat pe top au DA90000001 și DA90000002?"
        cards = [synthetic("DA90000001", 1, "10.02"), synthetic("DA90000002", 3, "10.00")]
        result = ask(question, records=cards)
        self.assertEqual(result.answer.highlights[0].text, "40,02 RON / 4 topuri ≈ 10,01 RON/top.")
        self.assertEqual(len(result.answer.highlights[0].evidence_ids), 4)
        provider = Mock()
        for q in ["Care e prețul mediu pe top la Târgoviște și Gorj?",
                  "Prețul mediu ponderat pe top pentru DA40892403 și DA40953191 și DA40737840?",
                  "Prețul mediu ponderat pe top la Târgoviște și Cluj?",
                  "Prețul mediu ponderat pe top la DA40892403 și DA99999999?"]:
            result = ask(q, generate=provider)
            self.assertNotEqual(result.answer.status, "ok", q)
            self.assertFalse(result.answer.highlights)
        provider.assert_not_called()

    def test_weighted_price_rejects_bad_totals_and_mismatched_packaging(self):
        for changes in ({"amount_total": "2000"}, {"quantity": None}, {"grammage_gsm": 90}):
            cards = [synthetic("DA90000001", 1, "10.02"), synthetic("DA90000002", 3, "10.00")]
            cards[1].update(changes)
            answer = ask("Prețul mediu ponderat pe top pentru DA90000001 și DA90000002?", records=cards).answer
            self.assertNotEqual(answer.status, "ok")
            self.assertFalse(answer.highlights)

    def test_other_formats_and_currencies_explain_why_they_are_unsupported(self):
        for wording, key in [("Prețul pe top din DA40892403 în dolari?", "moneda"),
                             ("Câte topuri A5 au fost în DA40953191?", "a5")]:
            result = ask(wording)
            self.assertNotEqual(result.answer.status, "ok")
            self.assertIn(key, result.answer.explanation.lower())

    def test_missing_grammage_is_not_an_authority_request(self):
        for weight in (85, 100):
            res = ask(f"Care e prețul pe top la hârtia A4 de {weight} g?")
            self.assertEqual(res.answer.status, "insufficient_evidence")
            self.assertIn(f"{weight} g/m²", res.answer.explanation)
            self.assertFalse(res.answer.highlights)

    def test_total_variants_and_unknown_buyer(self):
        for q in ["Cât au costat împreună DA40892403 și DA40953191?",
                  "Cât au costat împreună achizițiile din Târgoviște și Gorj?"]:
            fact = ask(q).answer.highlights[0]
            self.assertIn("24205 RON", fact.text)
            self.assertEqual(set(fact.evidence_ids), set(TOTALS))
        self.assertNotEqual(ask("De ce este totalul din Târgoviște mai mare decât în Cluj?").answer.status, "ok")

    def test_offline_benchmark_does_not_count_fallback_as_generation(self):
        report = evaluate(Mock(side_effect=TimeoutError()))
        self.assertEqual(report["cases_with_issues"], 0)
        self.assertEqual(report["statuses"], {"unavailable": 8, "unsupported": 2, "skipped": 4})
        self.assertEqual(report["explanations"], 0)

    def test_evaluator_catches_incorrect_generated_citations_and_ratio(self):
        local = ask(CASES[0].question)
        result = ask(CASES[0].question, generate=Mock(return_value=REPLY))
        bad = replace(result.generation, evidence_ids=TOTALS, explanation=REASON.replace("80", "180"))
        with patch("rag.evaluate_generation.ask", side_effect=[local, replace(result, generation=bad)]):
            row = evaluate_case(CASES[0], Mock())
        self.assertIn("wrong generated citations", row["issues"])
        self.assertIn("wrong volume explanation", row["issues"])
