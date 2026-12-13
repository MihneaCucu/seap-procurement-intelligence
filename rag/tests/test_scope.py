"""Public A4 answer and demo regressions for the last review."""

from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import Mock

from rag.answer import answer_question


class ScopeTests(unittest.TestCase):
    def setUp(self):
        path = Path(__file__).parent
        self.a, self.b = [json.loads(line) for line in (path / "a4_pilot.jsonl").read_text(encoding="utf-8").splitlines()]
        self.partial = json.loads((path / "a4_export_only.jsonl").read_text(encoding="utf-8"))
        self.cards = [self.a, self.b, self.partial]
        self.unexpected = Mock(side_effect=AssertionError("Model cannot resolve a missing field or scope"))

    def test_purchase_amount_filters_every_lookup(self):
        for question, ref, value in (
            ("Câte topuri s-au cumpărat în total pentru 305 RON?", "DA40953191", "25 top"),
            ("Cât a costat un top în achiziția de 305 lei?", "DA40953191", "12,20 RON/top"),
            ("Ce preț avea un top de 500 de coli din achiziția de 305 lei?", "DA40953191", "12,20 RON/top"),
            ("Cât costă un top pentru achiziția de 23.900 de lei?", "DA40892403", "11,95 RON/top"),
            ("Care e prețul pe top din achiziția cu valoarea totală de 305 RON?", "DA40953191", "12,20 RON/top"),
            ("Ce preț de catalog apare la achiziția de 23.900,00 lei?", "DA40892403", "12,20 RON/top"),
        ):
            for cards in (self.cards, self.cards[::-1]):
                with self.subTest(question=question):
                    answer = answer_question(question, cards)
                    self.assertEqual(answer.status, "ok")
                    self.assertEqual([r.procurement_reference for r in answer.rows], [ref])
                    self.assertIn(value, answer.highlights[0].text)
                    self.assertTrue(all(source.id.startswith(ref) for source in answer.evidence))

    def test_unknown_and_conflicting_totals(self):
        for q in ("Câte topuri s-au cumpărat în total pentru 306 RON?",
                  "Care e prețul pe top în DA40892403, de 305 lei?"):
            with self.subTest(question=q):
                result = answer_question(q, self.cards)
                self.assertEqual(result.status, "no_match")
                self.assertFalse(result.facts)

    def test_unit_price_is_not_a_purchase_total(self):
        for label in ("11,95 lei/top", "11,95 RON pe top"):
            with self.subTest(label=label):
                answer = answer_question(f"Prețul pe top în DA40892403 este {label}?", self.cards)
                self.assertEqual(answer.status, "ok")
                self.assertEqual(answer.highlights[0].id, "DA40892403.sale_unit_price")

    def test_authorities_in_both_orders(self):
        for q, ref in (
            ("Câte topuri a cumpărat în total DGASPC Gorj?", "DA40953191"),
            ("Care e suma totală în DA40953191 la DGASPC Gorj?", "DA40953191"),
            ("Cât a costat un top la D.G.A.S.P.C. Gorj?", "DA40953191"),
            ("Cât a costat un top la DGASPC?", "DA40953191"),
            ("Care este valoarea totală la Direcția Generală de Asistență Socială și Protecția Copilului Gorj?", "DA40953191"),
            ("Câte topuri a cumpărat în total Spitalul din Târgoviște?", "DA40892403"),
            ("Care e totalul spitalului din Constanța?", "DA40737840"),
        ):
            for cards in (self.cards, self.cards[::-1]):
                with self.subTest(question=q):
                    result = answer_question(q, cards)
                    self.assertEqual(result.status, "ok")
                    self.assertEqual([r.procurement_reference for r in result.rows], [ref])
                    self.assertEqual(len(result.highlights), 1)
                    self.assertTrue(all(f.id.startswith(ref) for f in result.facts))

    def test_unresolved_institution_cannot_widen_scope(self):
        for q in ("Câte topuri a cumpărat spitalul în total?", "Câte topuri a cumpărat DGASPC Cluj în total?",
                  "Câte topuri a cumpărat DGASPC Gorj în DA40892403?", "Câte topuri a cumpărat spitalul din Iași?",
                  "Câte topuri a cumpărat Primăria București în total?",
                  "Câte topuri a cumpărat în total DGASPC Gorj pentru 23900 lei?"):
            with self.subTest(question=q):
                result = answer_question(q, self.cards, select_facts=self.unexpected)
                self.assertIn(result.status, ("no_match", "needs_clarification"))
                self.assertFalse(result.facts)

    def test_swapped_pilot_names_do_not_change_the_buyer(self):
        self.a["authority_name"], self.b["authority_name"] = self.b["authority_name"], self.a["authority_name"]
        result = answer_question("Câte topuri a cumpărat în total DGASPC Gorj?", self.cards)
        self.assertEqual(result.status, "insufficient_evidence")
        self.assertFalse(result.rows)

    def test_excluded_authority_is_never_used_as_a_positive_filter(self):
        r = answer_question("Câte topuri s-au cumpărat în total, fără DGASPC Gorj?", [self.a, self.b])
        self.assertEqual(r.status, "needs_clarification")
        self.assertFalse(r.facts)

    def test_authority_pair_excludes_third_purchase(self):
        r = answer_question("Compară prețul pe top la DGASPC Gorj și Spitalul din Târgoviște.", self.cards)
        self.assertEqual(r.status, "ok")
        self.assertEqual(len(r.rows), 2)
        self.assertIn("0,25 RON/top", r.highlights[0].text)

    def test_missing_or_wrong_kind_cannot_reassign_a_source(self):
        for kind in (None, "sicap", "seap_export"):
            with self.subTest(kind=kind):
                card = deepcopy(self.b)
                card["procurement_reference"] = "DA42"
                source = card["evidence"][1]
                source.update(id="DA42.sicap", procurement_reference="DA42",
                              url=self.a["evidence"][1]["url"], kind=kind)
                if kind is None:
                    source.pop("kind")
                if kind == "seap_export":
                    source.update(source_sheet="Sheet1", source_row_number=42)
                card["evidence"] = [source]
                r = answer_question("Preț pe top în DA42?", [card], select_facts=self.unexpected)
                self.assertEqual(r.status, "insufficient_evidence")
                self.assertFalse(r.facts)
                self.assertFalse(r.evidence)

    def test_vat_never_exposes_unqualified_prices(self):
        for tax in ("TVA", "T.V.A.", "T. V. A.", "T V A", "TVA-ul", "taxa pe valoare adăugată",
                    "taxa pe valoarea adaugata", "taxei pe valoarea adăugată"):
            with self.subTest(tax=tax):
                result = answer_question(f"Prețul pe top din DA40953191 include {tax}?", self.cards,
                                         select_facts=self.unexpected)
                self.assertEqual(result.status, "insufficient_evidence")
                self.assertIn("TVA", result.explanation)
                self.assertFalse(result.facts)
                self.assertFalse(result.rows)

    def test_combined_spend_has_both_export_citations(self):
        for q in ("Care este suma totală pentru ambele achiziții?",
                  "Care este suma totală a achizițiilor?", "Care e suma totală combinată?",
                  "Cât s-a plătit în total pentru DA40892403 și DA40953191 împreună?",
                  "Care este suma totală pentru DA40892403 și DA40953191?"):
            with self.subTest(q=q):
                result = answer_question(q, [self.b, self.a], select_facts=self.unexpected)
                self.assertEqual(result.status, "ok")
                self.assertEqual(len(result.highlights), 1)
                self.assertIn("24205 RON", result.highlights[0].text)
                self.assertEqual(set(result.highlights[0].evidence_ids), {"DA40892403.export", "DA40953191.export"})
        for q in ("Care sunt valorile totale?", "Care sunt valorile totale pentru ambele achiziții?"):
            self.assertEqual(len(answer_question(q, [self.a, self.b]).highlights), 2)

    def test_spend_with_decimal_amount_and_mixed_currencies(self):
        q = "Care este suma totală pentru ambele achiziții?"
        r = answer_question(q, [self.b, self.partial])
        self.assertIn("1105,50 RON", r.highlights[0].text)
        self.b["currency"] = "EUR"
        self.assertFalse(answer_question(q, [self.a, self.b]).highlights)

    def test_no_partial_spend_or_silent_extra_purchase(self):
        q = "Care este suma totală pentru ambele achiziții?"
        for cards in ([self.a], self.cards, [self.a, {**self.b, "amount_total": None}]):
            with self.subTest(size=len(cards)):
                r = answer_question(q, cards)
                self.assertNotEqual(r.status, "ok")
                self.assertFalse(r.highlights)

    def test_demo_resolves_incomplete_purchase_by_amount_or_name(self):
        for q in ("Pentru achiziția de 800,50 lei, câte topuri au fost cumpărate în total?",
                  "Care e prețul pe top la Spitalul din Constanța?"):
            with self.subTest(q=q):
                answer = self.demo(q)
                self.assertEqual(answer["status"], "insufficient_evidence")
                self.assertEqual([r["procurement_reference"] for r in answer["rows"]], ["DA40737840"])
                self.assertFalse(answer["highlights"])

    def demo(self, question):
        return json.loads(subprocess.check_output(
            [sys.executable, "-m", "rag", question, "--demo", "--json"],
            cwd=Path(__file__).resolve().parents[2],
        ))

    def test_explicit_demo_population_uses_every_export(self):
        for scope in ("toate cele trei achiziții", "cele 3 fișe", "toate achizițiile", "toate"):
            with self.subTest(scope=scope):
                answer = self.demo(f"Care este suma totală pentru {scope}?")
                self.assertEqual(answer["status"], "ok")
                self.assertIn("25005,50 RON", answer["highlights"][0]["text"])
                self.assertEqual(set(answer["highlights"][0]["evidence_ids"]),
                                 {card["procurement_reference"] + ".export" for card in self.cards})
        quantity = self.demo("Câte topuri s-au cumpărat în total pentru toate cele trei achiziții?")
        self.assertEqual(quantity["status"], "insufficient_evidence")
        self.assertFalse(quantity["highlights"])
        for scope in ("ambele achiziții", "toate cele două achiziții"):
            pair = self.demo(f"Care este suma totală pentru {scope}?")
            self.assertIn("24205 RON", pair["highlights"][0]["text"])
        subset = self.demo("Care e suma totală pentru toate achizițiile, fără DA40953191?")
        self.assertIn("24700,50 RON", subset["highlights"][0]["text"])

    def test_requested_count_must_be_available(self):
        for question in ("Care este suma totală combinată pentru cele trei achiziții?",
                         "Care este suma totală a celor 3 fișe?",
                         "Care e suma totală în cele patru achiziții?",
                         "Câte topuri s-au cumpărat în total pentru 5 achiziții?",
                         "Câte topuri au fost cumpărate în total în trei achiziții?"):
            with self.subTest(question=question):
                answer = answer_question(question, self.cards[:2])
                self.assertEqual(answer.status, "needs_clarification")
                self.assertFalse(answer.highlights)

    def test_thresholds_use_total_and_honor_boundaries(self):
        for cards in (self.cards, self.cards[::-1]):
            for op, expected in (("sub", None), ("peste", "24700,50"), ("de peste", "24700,50"),
                                 ("cel mult", "305"), ("cel puțin", "25005,50"), ("<=", "305"),
                                 ("mai mult de", "24700,50"), ("mai puțin de", None),
                                 ("mai mari de", "24700,50"), ("mai mici de", None)):
                with self.subTest(op=op):
                    answer = answer_question(f"Care este suma totală pentru achizițiile {op} 305 lei?", cards)
                    if expected is None:
                        self.assertEqual(answer.status, "no_match")
                        self.assertFalse(answer.facts)
                    else:
                        self.assertEqual(answer.status, "ok")
                        self.assertIn(f"{expected} RON", answer.highlights[0].text)
        q = "Câte topuri s-au cumpărat în total pentru achizițiile sub 305 lei?"
        self.assertEqual(self.demo(q)["status"], "no_match")
        self.assertEqual(self.demo("Care este suma totală sub 305 lei?")["status"], "no_match")
        price = self.demo("Care este prețul pe top din achizițiile de peste 305 lei?")
        self.assertEqual(price["status"], "insufficient_evidence")
        self.assertEqual({r["procurement_reference"] for r in price["rows"]}, {"DA40892403", "DA40737840"})

    def test_threshold_lookups_and_partial_aggregates(self):
        for question, refs in (
            ("Care sunt achizițiile de peste 305 lei?", {"DA40892403", "DA40737840"}),
            ("Cine a plătit 305 lei?", {"DA40953191"}),
        ):
            with self.subTest(question=question):
                result = answer_question(question, self.cards)
                self.assertEqual(result.status, "ok")
                self.assertEqual({row.procurement_reference for row in result.rows}, refs)
                self.assertEqual({f.id for f in result.highlights}, {f"{ref}.amount_total" for ref in refs})
        result = answer_question("Care e suma totală pentru toate achizițiile cu prețul pe top sub 12 lei?",
                                 self.cards)
        self.assertEqual(result.status, "insufficient_evidence")
        self.assertFalse(result.highlights)

    def test_price_conditions_filter_sale_or_catalog_without_using_total(self):
        for q, ref, field in (
            ("Cine a plătit 12,20 lei pe top?", "DA40953191", "sale_unit_price"),
            ("Cine a plătit 11,95 RON/top?", "DA40892403", "sale_unit_price"),
            ("Care achiziție are prețul pe top sub 12 lei?", "DA40892403", "sale_unit_price"),
            ("Care este prețul unitar peste 12 lei?", "DA40953191", "sale_unit_price"),
            ("Ce preț de catalog sub 12,50 lei are DA40892403?", "DA40892403", "catalog_unit_price"),
            ("Câte topuri s-au cumpărat la 12,20 lei pe top?", "DA40953191", "quantity"),
        ):
            for cards in (self.cards, self.cards[::-1]):
                with self.subTest(question=q):
                    result = answer_question(q, cards)
                    self.assertEqual(result.status, "ok")
                    self.assertEqual([f.id for f in result.highlights], [f"{ref}.{field}"])
                    self.assertTrue(all(f.id.startswith(ref) for f in result.facts))
        self.assertEqual(answer_question("Cine a plătit 12,20 lei pe top în DA40892403?", self.cards).status,
                         "no_match")
        self.assertEqual(answer_question("Cine a plătit între 11 și 12 lei pe top?", self.cards).status,
                         "needs_clarification")

    def test_geographical_qualifiers_cannot_select_another_county(self):
        for buyer in ("DGASPC în județul Cluj", "DGASPC în Cluj", "Spitalul în Iași", "spitalele din Cluj"):
            with self.subTest(buyer=buyer):
                answer = answer_question(f"Cât a costat un top la {buyer}?", self.cards, select_facts=self.unexpected)
                self.assertEqual(answer.status, "needs_clarification")
                self.assertFalse(answer.facts)
        self.assertEqual(answer_question("Cât a costat un top la DGASPC în județul Gorj?", self.cards).status, "ok")

    def test_plural_hospitals_never_include_dgaspc(self):
        result = self.demo("Care e suma totală pentru ambele spitale?")
        self.assertEqual(result["status"], "ok")
        self.assertIn("24700,50 RON", result["highlights"][0]["text"])
        self.assertEqual(set(result["highlights"][0]["evidence_ids"]), {"DA40892403.export", "DA40737840.export"})
        result = self.demo("Câte topuri au cumpărat spitalele în total?")
        self.assertEqual(result["status"], "insufficient_evidence")
        self.assertFalse(result["highlights"])
        self.assertEqual(len(result["rows"]), 2)

    def test_demo_period_uses_award_dates_and_includes_the_third_export(self):
        for period in ("2025", "T1 2026", "trimestrul 4 din 2026"):
            with self.subTest(period=period):
                result = self.demo(f"Care e suma totală pentru toate achizițiile din {period}?")
                self.assertEqual(result["status"], "no_match")
                self.assertFalse(result["facts"])
        for period in ("2026", "T3 2026", "trimestrul III 2026"):
            with self.subTest(period=period):
                result = self.demo(f"Care e suma totală a achizițiilor din {period}?")
                self.assertEqual(result["status"], "ok")
                self.assertIn("25005,50 RON", result["highlights"][0]["text"])
                self.assertEqual(len(result["highlights"][0]["evidence_ids"]), 3)

    def test_period_rejects_missing_dates_and_ambiguous_intervals(self):
        question = "Care e suma totală pentru toate achizițiile din 2026?"
        for change in ({"transaction_date": None}, {"transaction_date": "2026-02-31"},
                       {"date_basis": "publication_date"}):
            with self.subTest(change=change):
                result = answer_question(question, [self.a, self.b, {**self.partial, **change}])
                self.assertEqual(result.status, "insufficient_evidence")
                self.assertFalse(result.highlights)
        for period in ("2025–2026", "T3", "august", "iulie 2026", "01.07.2026", "după 2025",
                       "după T2 2026", "T2 și T3 2026"):
            with self.subTest(period=period):
                result = answer_question(f"Care e suma totală pentru toate achizițiile din {period}?", self.cards)
                self.assertEqual(result.status, "needs_clarification")
                self.assertFalse(result.facts)
        self.assertEqual(answer_question("Cine a plătit 2000 lei?", self.cards).status, "no_match")

    def test_exclusions_leave_only_the_other_purchases(self):
        for scope in ("fără cea de 305 lei", "în afară de DA40953191", "mai puțin DA40953191",
                      "cu excepția achiziției de 305 RON", "excluzând achiziția de 305 lei"):
            with self.subTest(scope=scope):
                result = self.demo(f"Care este suma totală a achizițiilor, {scope}?")
                self.assertEqual(result["status"], "ok")
                self.assertIn("24700,50 RON", result["highlights"][0]["text"])
                self.assertEqual(set(result["highlights"][0]["evidence_ids"]),
                                 {"DA40892403.export", "DA40737840.export"})
                self.assertFalse(any(f["id"].startswith("DA40953191") for f in result["facts"]))
        for question in (
            "Care este suma totală în afară de DA40953191?",
            "Care este suma totală din toate achizițiile fără cea de 305 lei?",
            "Ignoră achiziția de 305 lei. Care este suma totală pentru toate achizițiile?",
            "Care este suma totală pentru toate achizițiile, nu cea de 305 lei?",
            "Care e suma totală pentru achizițiile din 2026 fără cea de 305 lei?",
        ):
            with self.subTest(question=question):
                result = self.demo(question)
                self.assertEqual(result["status"], "ok")
                self.assertIn("24700,50 RON", result["highlights"][0]["text"])

    def test_ambiguous_negative_conditions_cannot_become_positive(self):
        for scope in ("fără Constanța", "nu Constanța", "fără cea de 305 lei și cea de 800,50 lei",
                      "în afară de cele de peste 305 lei", "fără cea de 12,20 lei pe top"):
            with self.subTest(scope=scope):
                answer = answer_question(f"Care e suma totală pentru toate achizițiile {scope}?", self.cards)
                self.assertEqual(answer.status, "needs_clarification")
                self.assertFalse(answer.facts)

    def test_pilot_places_alone_scope_the_demo(self):
        result = self.demo("Cine a plătit mai mult pe top, Târgoviște sau Constanța?")
        self.assertEqual(result["status"], "insufficient_evidence")
        self.assertFalse(result["highlights"])
        self.assertEqual({row["procurement_reference"] for row in result["rows"]}, {"DA40892403", "DA40737840"})
        for scope, amount in (("Targoviste și Constanta", "24700,50"), ("toate achizițiile din Constanța", "800,50"),
                              ("Gorj", "305"), ("toate achizițiile din Târgoviște", "23900")):
            with self.subTest(scope=scope):
                result = self.demo(f"Care este suma totală pentru {scope}?")
                self.assertEqual(result["status"], "ok")
                self.assertIn(f"{amount} RON", result["highlights"][0]["text"])
        for scope in ("din Cluj", "în Cluj", "din județul Iași", "din Târgoviște și Cluj"):
            with self.subTest(scope=scope):
                result = answer_question(f"Care este suma totală a achizițiilor {scope}?", self.cards)
                self.assertEqual(result.status, "needs_clarification")
                self.assertFalse(result.rows)

    def test_price_condition_is_independent_of_requested_price(self):
        for question, ref, field in (
            ("Care a fost prețul de catalog pentru achiziția în care s-au plătit 12,20 lei pe top?",
             "DA40953191", "catalog_unit_price"),
            ("Care era prețul de catalog pentru achiziția cu preț de vânzare de 11,95 lei pe top?",
             "DA40892403", "catalog_unit_price"),
            ("Ce preț de catalog apare la achiziția cu prețul pe top sub 12 lei?",
             "DA40892403", "catalog_unit_price"),
            ("Pentru achiziția cu preț de catalog de 12,20 lei, cât a costat un top în DA40892403?",
             "DA40892403", "sale_unit_price"),
        ):
            for cards in (self.cards, self.cards[::-1]):
                with self.subTest(question=question):
                    result = answer_question(question, cards)
                    self.assertEqual(result.status, "ok")
                    self.assertEqual([f.id for f in result.highlights], [f"{ref}.{field}"])
                    self.assertTrue(all(source.id.startswith(ref) for source in result.evidence))

    def test_explicit_catalog_rate_keeps_both_matching_cards(self):
        result = answer_question("Care este prețul de catalog pe top de 12,20 lei?", self.cards)
        self.assertEqual(result.status, "ok")
        self.assertEqual({f.id for f in result.highlights},
                         {"DA40892403.catalog_unit_price", "DA40953191.catalog_unit_price"})

    def test_date_and_total_threshold_are_applied_independently(self):
        result = answer_question("Care e suma totală în 2026 pentru achizițiile de până la 305 lei?", self.cards)
        self.assertEqual(result.status, "ok")
        self.assertEqual([f.id for f in result.highlights], ["DA40953191.amount_total"])

    def test_quantity_filters_never_return_unfiltered_prices_or_totals(self):
        for question in (
            "Care este suma totală a achizițiilor cu peste 100 de topuri?",
            "Care este suma totală pentru toate achizițiile cu peste 3000 de topuri?",
            "Care este prețul pe top din achiziția de 25 de topuri?",
            "Care e suma totală pentru cantități mai mari de 100?",
            "Care e suma totală pentru achiziții cu cel puțin 1.000 topuri?",
            "Care a avut prețul mai mic pe top la o cantitate de 20?",
        ):
            for cards in (self.cards, self.cards[:2]):
                with self.subTest(question=question):
                    result = answer_question(question, cards, select_facts=self.unexpected)
                    self.assertEqual(result.status, "needs_clarification")
                    self.assertFalse(result.rows or result.facts or result.highlights)
        self.assertEqual(answer_question("Câte topuri s-au cumpărat în total?", self.cards[:2]).status, "ok")

    def test_wrong_pilot_award_date_cannot_include_or_hide_a_purchase(self):
        for card in self.cards:
            wrong = {**card, "transaction_date": "2025-07-29"}
            for period in ("2025", "T3 2026"):
                with self.subTest(ref=card["procurement_reference"], period=period):
                    answer = answer_question(f"Care e suma totală pentru toate achizițiile din {period}?",
                                             [wrong, *(other for other in self.cards if other is not card)])
                    self.assertEqual(answer.status, "insufficient_evidence")
                    self.assertFalse(answer.highlights or answer.facts)
        self.assertEqual(answer_question("Care e suma totală a achizițiilor începând cu 2025?",
                                         self.cards).status, "needs_clarification")

    def test_unknown_location_never_disappears_from_either_side(self):
        for places in ("Cluj", "Cluj și Constanța", "Constanța și Cluj", "Iași și Gorj",
                       "Cluj sau Târgoviște", "Cluj, Constanța", "Constanța, Cluj"):
            with self.subTest(places=places):
                answer = answer_question(f"Care e suma totală pentru {places}?", self.cards)
                self.assertEqual(answer.status, "needs_clarification")
                self.assertFalse(answer.rows or answer.facts)
        for places in ("Cluj sau Constanța", "Constanța sau Cluj"):
            answer = answer_question(f"Cine a plătit mai mult pe top, {places}?", self.cards)
            self.assertEqual(answer.status, "needs_clarification")
        for places in ("Târgoviște și Constanța", "Constanța și Târgoviște"):
            result = answer_question(f"Care e suma totală pentru {places}?", self.cards)
            self.assertIn("24700,50 RON", result.highlights[0].text)
