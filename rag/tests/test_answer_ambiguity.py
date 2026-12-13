"""Ambiguous scopes and money conditions must not silently become simpler questions."""
import unittest
from unittest.mock import Mock

from rag.answer import answer_question
from rag.tests.test_unseen_answers import purchase


class AmbiguityTests(unittest.TestCase):
    def setUp(self):
        self.cards = [purchase(1, "Biroul Central 5"), purchase(2, "Biroul Central 5"),
                      purchase(3, "Administrația Parcului")]
        for card, month in zip(self.cards, ("01", "06", "08")):
            card.update(date_basis="award_date", transaction_date=f"2026-{month}-01")

    def refuse(self, *questions):
        for question in questions:
            for cards in (self.cards, self.cards[::-1]):
                with self.subTest(q=question, first=cards[0]["procurement_reference"]):
                    selector = Mock()
                    ans = answer_question(question, cards, select_facts=selector)
                    self.assertIn(ans.status, ("needs_clarification", "no_match"))
                    self.assertFalse(ans.rows or ans.highlights or ans.facts or ans.evidence)
                    selector.assert_not_called()

    def test_buyer_rank_cannot_substitute_a_single_purchase_for_cumulative_spending(self):
        # The largest DA belongs to the buyer with the lower combined spend.
        self.refuse("Care instituție a plătit mai mult în total?", "Cine a cheltuit cel mai mult în total?")
        scoped = answer_question("Care achiziție are valoarea totală cea mai mare?", self.cards)
        self.assertEqual(scoped.status, "ok")
        self.assertTrue(scoped.highlights[0].text.startswith("DA81000003 "))
        self.cards[1]["authority_name"] = "Denumire veche"
        for card in self.cards[:2]:
            card["authority_id"] = "same-buyer"
        self.refuse("Cine are cel mai mare total?")

    def test_invalid_or_incomplete_da_cannot_mean_every_card(self):
        self.refuse("Care e prețul pe top din achiziția DA?", "Ce cantitate are DA-ABC?",
                    "Pentru ce total apare DA81000002 și DA-xx?", "Ce preț pe top are DA-?")
        valid = answer_question("Dă-mi calculul totalului pentru DA-81000002.", self.cards)
        self.assertEqual(valid.status, "ok")

    def test_unqualified_threshold_and_ambiguous_decimals_cannot_be_ignored(self):
        self.refuse("Care e suma totală peste 140?", "Care e prețul pe top la 13,999 lei?",
                    "Câte topuri s-au cumpărat la 11,2,3 RON?", "Care e totalul sub 1.20.50 RON?",
                    "Care este prețul pe top sub 11 și peste 8 lei?",
                    "Care este suma totală pentru achizițiile de 300 de lei și 120?")
        valid = answer_question("Care sunt valorile totale sub 136,70 lei?", self.cards)
        self.assertEqual([r.procurement_reference for r in valid.rows], ["DA81000001"])

    def test_weight_spelling_must_not_erase_a_requested_specification(self):
        self.refuse(*(f"Care e prețul pe top în DA81000003 pentru hârtie de {g}?"
                      for g in ("75 gmp", "75grmp", "75 g/m2", "75 de grame")),
                    "Ce preț pe top apare cu gramajul de 70?", "Prețul pe top cu gramaj 90?",
                    "Ce preț pe top apare în DA81000003 la un gramaj de 90?")
        for g in ("80 gmp", "80grmp", "80 g/m²", "80 de grame"):
            with self.subTest(g=g):
                result = answer_question(f"Prețul pe top la {g}?", self.cards)
                self.assertEqual(result.status, "ok")

    def test_exclusion_verbs_do_not_turn_into_positive_references(self):
        for expression in ("exclud", "excludem", "excludeți", "exceptând"):
            ans = answer_question(f"Care e suma totală dacă {expression} DA81000002?", self.cards)
            self.assertEqual(ans.status, "ok")
            self.assertEqual({r.procurement_reference for r in ans.rows}, {"DA81000001", "DA81000003"})
            self.assertEqual(ans.highlights[0].id, "comparison.spend_sum")
        excluded = answer_question("Care e totalul în T2 2026 dacă exclud DA81000002?", self.cards)
        self.assertEqual(excluded.status, "no_match")
        self.assertFalse(excluded.rows)

    def test_unsupported_order_statistics_are_not_individual_hits(self):
        self.refuse("Care este prețul maxim și minim pe top sub 15 lei?",
                    "Care sunt cele mai mici două prețuri pe top?",
                    "Care este al doilea cel mai mic preț pe top?",
                    "Care sunt prețurile pe top ordonate descrescător?",
                    "Care este cel mai mic preț de catalog sub 20 lei pe top?",
                    "Care este suma totală pentru cele trei și cele două achiziții?")

    def test_unsupported_relative_periods_never_become_single_quarter_or_all_time(self):
        self.refuse("Care e suma totală din anul precedent?", "Care este suma totală din anul anterior?",
                    "Care e suma totală a achizițiilor anterioare T2 2026?",
                    "Care e suma totală până în trimestrul III 2026?",
                    "Care este suma totală după trimestrul al II-lea 2026?")

    def test_unknown_subjects_after_a_verb_and_valid_price_questions(self):
        self.refuse("Cât a cheltuit Biroul Central 7 în total?",
                    "Ce valori totale a înregistrat Centrala Munților?",
                    "Ce sume totale a raportat Sectorul Verde?")
        for q in ("La ce preț pe top a cumpărat Administrația Parcului?",
                  "Ce preț pe top apare pentru Administrația Parcului?"):
            a = answer_question(q, self.cards)
            self.assertEqual(a.status, "ok")
            self.assertEqual([r.procurement_reference for r in a.rows], ["DA81000003"])

    def test_each_of_two_explicit_buyers_can_have_its_own_preposition(self):
        a = answer_question("Cât s-a plătit în total la Biroul Central 5 și la Administrația Parcului?", self.cards)
        self.assertEqual(a.status, "ok")
        self.assertEqual(a.highlights[0].id, "comparison.spend_sum")
        self.assertIn("410,28 RON", a.highlights[0].text)
        self.assertEqual(len(a.highlights[0].evidence_ids), 3)
