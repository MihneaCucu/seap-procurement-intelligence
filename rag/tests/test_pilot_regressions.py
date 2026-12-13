"""Questions and data mutations from the second review of the A4 pilot."""

from copy import deepcopy
from decimal import Decimal
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

from rag.answer import answer_question
from rag.benchmark_local import SCREENING_CASES, candidate_facts
from rag.evaluate_answers import evaluate


class PilotTests(unittest.TestCase):
    def setUp(self):
        path = Path(__file__).parent
        self.a, self.b = [json.loads(line) for line in (path / "a4_pilot.jsonl").read_text(encoding="utf-8").splitlines()]
        self.partial = json.loads((path / "a4_export_only.jsonl").read_text(encoding="utf-8"))
        self.pair = [self.a, self.b]
        self.unexpected = Mock(side_effect=AssertionError("unexpected selector call"))

    def synthetic(self, number):
        record = deepcopy(self.b)
        ref = f"DA{number}"
        record["procurement_reference"] = ref
        for source in record["evidence"]:
            source.update(procurement_reference=ref, id=ref + "." + source["kind"])
            source.pop("excerpt")
            if source["kind"] == "sicap_page":
                source["url"] = f"https://example.org/purchase/{number}"
            else:
                source["source_row_number"] = number
        return record

    def test_equal_high_prices_do_not_claim_a_winner(self):
        pair = [self.synthetic(1), self.synthetic(2)]
        result = answer_question("Cine a plătit mai mult pe top?", pair)
        self.assertEqual(result.status, "ok")
        self.assertIn("egalitate", result.highlights[0].text)
        self.assertIn("mai mare", result.highlights[0].text)

    def test_shared_export_is_valid_only_for_distinct_rows(self):
        for index, field in ((0, "source_row_number"), (1, "url")):
            pair = [self.synthetic(1), self.synthetic(2)]
            pair[0]["evidence"][index][field] = pair[1]["evidence"][index][field]
            result = answer_question("Compară prețul pe top.", pair, select_facts=self.unexpected)
            self.assertEqual(result.status, "insufficient_evidence")
            self.assertFalse(result.highlights)

    def test_multiple_hits_and_large_comparison_require_clarification(self):
        many = [self.synthetic(i) for i in range(1, 21)]
        for question in ("Arată calculul totalului de 305 lei.",
                         "Care a avut prețul mai mic pe top și ce explică diferența dintre totaluri?"):
            result = answer_question(question, many, select_facts=self.unexpected)
            self.assertEqual(result.status, "needs_clarification")
            self.assertFalse(result.highlights)

    def test_generic_arithmetic_is_still_checked(self):
        card = self.synthetic(7)
        card["sale_unit_price"] = "11.00"
        result = answer_question("Arată calculul totalului.", [card])
        self.assertEqual(result.status, "insufficient_evidence")
        self.assertIsNone(result.rows[0].sale_unit_price)
        self.assertEqual(result.rows[0].amount_total, Decimal("305"))

    def test_quantity_in_total_is_never_money(self):
        for question in ("Câte topuri s-au cumpărat în total?", "Ce cantitate a fost cumpărată în total?",
                         "Care este numărul total de topuri?"):
            with self.subTest(question=question):
                result = answer_question(question, [self.partial])
                self.assertEqual(result.status, "insufficient_evidence")
                self.assertFalse(result.highlights)
                self.assertIn("cantitate", result.explanation)
                self.assertEqual(answer_question(question, [self.a]).highlights[0].id, "DA40892403.quantity")
                combined = answer_question(question, self.pair)
                self.assertIn("2025 topuri", combined.highlights[0].text)
                self.assertEqual(set(combined.highlights[0].evidence_ids), {"DA40892403.sicap", "DA40953191.sicap"})

    def test_total_comparison_ignores_unit_price_context(self):
        for question in ("Cine a plătit mai mult în total dacă prețurile pe top sunt apropiate?",
                         "Cine are totalul mai mare dacă prețurile pe top sunt aproape egale?",
                         "Care este suma totală cea mai mare?",
                         "Dacă prețurile pe top sunt apropiate, cine a plătit mai mult în total?"):
            for pair in (self.pair, self.pair[::-1]):
                with self.subTest(question=question):
                    answer = answer_question(question, pair)
                    self.assertEqual(answer.status, "ok")
                    fact = answer.highlights[0]
                    self.assertTrue(fact.text.startswith("DA40892403 "))
                    self.assertIn("23900 RON", fact.text)
                    self.assertEqual(set(fact.evidence_ids), {"DA40892403.export", "DA40953191.export"})
        result = answer_question("Cine a plătit mai puțin în total?", self.pair)
        self.assertTrue(result.highlights[0].text.startswith("DA40953191 "))

    def test_comparison_respects_the_main_clause(self):
        for q in ("Care este diferența de preț pe top dacă diferă cantitățile?",
                  "Care a avut prețul mai mic pe top și de ce e mai mare totalul?"):
            with self.subTest(q=q):
                self.assertEqual(answer_question(q, self.pair).highlights[0].id, "comparison.unit_price")
        result = answer_question("Ce preț a avut un top de 75 de grame în DA40892403?", self.pair)
        self.assertEqual(result.status, "needs_clarification")

    def test_mixed_measurements_require_clarification(self):
        result = answer_question("Cine a plătit mai mult în total pentru un top de hârtie?", self.pair)
        self.assertEqual(result.status, "needs_clarification")

    def test_money_scopes_breakdown_in_both_orders(self):
        for money, ref in (("23.900 RON", "DA40892403"), ("23 900,00 lei", "DA40892403"),
                           ("23900.00 RON", "DA40892403"), ("305 lei", "DA40953191")):
            for pair in (self.pair, self.pair[::-1]):
                with self.subTest(money=money):
                    result = answer_question(f"Arată calculul totalului de {money}.", pair)
                    self.assertEqual(result.status, "ok")
                    self.assertEqual([f.id for f in result.highlights], [f"comparison.{ref}.total"])
                    self.assertEqual([row.procurement_reference for row in result.rows], [ref])
                    self.assertTrue(all(source.id.startswith(ref) for source in result.evidence))

    def test_unknown_or_conflicting_amount_cannot_return_an_unrelated_calculation(self):
        for q in ("Arată calculul pentru 999.999 RON.", "Arată calculul totalului de 305 lei în DA40892403."):
            with self.subTest(q=q):
                result = answer_question(q, self.pair)
                self.assertEqual(result.status, "no_match")
                self.assertFalse(result.facts)
        partial = answer_question("Arată calculul pentru 800,50 lei.", [*self.pair, self.partial])
        self.assertEqual(partial.status, "insufficient_evidence")
        self.assertEqual(partial.rows[0].amount_total, Decimal("800.50"))

    def test_ignore_excluded_references(self):
        for q in ("Ignoră DA40892403. Cât a costat un top în DA40953191?",
                  "Care e prețul pe top din DA40953191, nu din DA40892403?",
                  "Prețul pe top pentru DA40953191, nu DA40737840?",
                  "Care e prețul pe top în DA40953191, nu DA00000000?",
                  "Excluzând DA40892403, care este prețul pe top în DA40953191?",
                  "Ignoră DA40892403 și DA40737840. Cât a costat un top în DA40953191?",
                  "Cât a costat un top, fără DA40892403?"):
            with self.subTest(q=q):
                result = answer_question(q, self.pair)
                self.assertEqual([r.procurement_reference for r in result.rows], ["DA40953191"])
        self.assertFalse(answer_question("Cât a costat un top în DA40953191X?", self.pair).rows)

    def test_duplicate_or_swapped_sicap_urls(self):
        first, second = [record["evidence"][1] for record in self.pair]
        original = first["url"]
        first["url"] = second["url"]
        for url in (second["url"], original):
            second["url"] = url
            result = answer_question("Compară prețul pe top.", self.pair, select_facts=self.unexpected)
            self.assertEqual(result.status, "insufficient_evidence")
            self.assertFalse(result.highlights)
        self.assertFalse(answer_question("Preț pe top în DA40892403?", self.pair).highlights)

    def test_matching_multiplication_cannot_override_the_source(self):
        self.a.update(sale_unit_price="12.20", amount_total="24400")
        result = answer_question("Detalii pentru DA40892403.", self.pair, select_facts=self.unexpected)
        self.assertEqual(result.status, "insufficient_evidence")
        self.assertFalse(result.facts)
        self.assertFalse(result.highlights)
        self.assertFalse(any(row.sale_unit_price or row.amount_total for row in result.rows))

    def test_known_location_cannot_be_relabelled_as_another_purchase(self):
        card = self.synthetic(17)
        card["evidence"][1]["url"] = self.a["evidence"][1]["url"]
        result = answer_question("Preț pe top în DA17?", [card])
        self.assertEqual(result.status, "insufficient_evidence")
        self.assertFalse(result.highlights)

    def test_tampered_row_or_excerpt(self):
        for field, value in (("source_row_number", 570117), ("excerpt", "Suma este 999 RON.")):
            a = deepcopy(self.a)
            a["evidence"][0][field] = value
            result = answer_question("Ce sumă totală apare în DA40892403?", [a])
            self.assertEqual(result.status, "insufficient_evidence")
            self.assertFalse(result.highlights)
            self.assertIsNone(result.rows[0].amount_total)

    def test_malformed_input_gives_value_error(self):
        for bad in (None, 42, [], {**self.a, "evidence": [None]}, {**self.a, "evidence": None}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                answer_question("Preț pe top în DA40892403?", [bad])

    def test_difference_and_ratio_are_separate_targets(self):
        diff = answer_question(SCREENING_CASES[2].question, self.pair).highlights[0]
        ratio = answer_question("Care e raportul cantităților?", self.pair).highlights[0]
        self.assertNotEqual(diff.id, ratio.id)
        self.assertEqual(diff.id, SCREENING_CASES[2].expected)
        pool = {fact.id: fact for fact in candidate_facts()}
        self.assertIn("1975 topuri", pool[diff.id].text)
        self.assertIn("80 de ori", pool[ratio.id].text)

    def test_reverse_and_independent_selector_score(self):
        def wrong(question, facts):
            return [next(f.id for f in facts if f.id.endswith(".amount_total"))]

        results = evaluate(wrong, reverse=True)
        self.assertEqual(len(results), 24)
        self.assertFalse(any(r["errors"] for r in results))
        self.assertEqual([r["selector_top1"] for r in results if r["selector_calls"]], [False] * 3)

    def test_conflicts_survive_scope_filters(self):
        pair = [self.synthetic(1), self.synthetic(2)]
        pair[1]["authority_name"] = "Spitalul din Târgoviște"
        pair[0]["evidence"][1]["url"] = pair[1]["evidence"][1]["url"]
        for q in ("Preț pe top în DA1?", "Preț pe top la DGASPC?", "Preț pe top fără DA2?"):
            with self.subTest(question=q):
                answer = answer_question(q, pair)
                self.assertEqual(answer.status, "insufficient_evidence")
                self.assertFalse(answer.highlights)
                self.assertIsNone(answer.rows[0].sale_unit_price)

    def test_cli_da_cannot_hide_a_shared_export_row(self):
        pair = [self.synthetic(1), self.synthetic(2)]
        pair[1]["evidence"][0]["source_row_number"] = pair[0]["evidence"][0]["source_row_number"]
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "cards.jsonl"
            path.write_text("\n".join(map(json.dumps, pair)), encoding="utf-8")
            result = json.loads(subprocess.check_output(
                [sys.executable, "-m", "rag", "Care e valoarea totală?", "--cards", str(path),
                 "--da", "DA1", "--json"], cwd=Path(__file__).resolve().parents[2],
            ))
        self.assertEqual(result["status"], "insufficient_evidence")
        self.assertFalse(result["highlights"])
        self.assertIsNone(result["rows"][0]["amount_total"])

    def test_quarter_boundaries_filter_before_summing(self):
        dates = ("2025-07-01", "2026-06-30", "2026-07-01", "2026-09-30", "2026-10-01")
        cards = [dict(self.synthetic(i), transaction_date=day) for i, day in enumerate(dates, 1)]
        for order in (cards, cards[::-1]):
            result = answer_question("Care este suma totală pentru toate achizițiile din T3 2026?", order)
            self.assertEqual(result.status, "ok")
            self.assertEqual({row.procurement_reference for row in result.rows}, {"DA3", "DA4"})
            self.assertIn("610 RON", result.highlights[0].text)
            self.assertEqual(set(result.highlights[0].evidence_ids), {"DA3.seap_export", "DA4.seap_export"})
