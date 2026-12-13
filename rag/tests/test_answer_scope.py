"""Answer-layer regressions on invented procurement cards, in both input orders."""
from decimal import Decimal
import unittest
from unittest.mock import Mock

from rag.answer import answer_question
from rag.tests.test_unseen_answers import purchase


class AnswerScopeTests(unittest.TestCase):
    def setUp(self):
        self.buyer = "Centrul pentru Învățare 2019"
        self.cards = [purchase(1, self.buyer), purchase(2, "Delta Verde"),
                      purchase(3, self.buyer), purchase(4, "Delta Verde Vest")]
        for n, card in enumerate(self.cards):
            card.update(date_basis="award_date", transaction_date=f"2026-0{n + 5}-01")
        self.blocked = Mock(side_effect=AssertionError("Model cannot resolve scope"))

    def check_scope(self, question, numbers, field):
        expected = {f"DA{81000000 + i}" for i in numbers}
        for cards in (self.cards, self.cards[::-1]):
            with self.subTest(question=question, first=cards[0]["procurement_reference"]):
                answer = answer_question(question, cards)
                self.assertEqual(answer.status, "ok", answer.explanation)
                self.assertEqual({row.procurement_reference for row in answer.rows}, expected)
                self.assertEqual({f.id for f in answer.highlights}, {f"{ref}.{field}" for ref in expected})
                suffix = "total" if field == "amount_total" else "price"
                for fact in answer.highlights:
                    self.assertEqual(fact.evidence_ids, (fact.id.split(".")[0] + "." + suffix,))
                self.assertEqual({e.id.split(".")[0] for e in answer.evidence}, expected)

    def check_empty(self, question, statuses=("needs_clarification",), cards=None):
        data = self.cards if cards is None else cards
        for order in (data, data[::-1]):
            with self.subTest(question=question, first=order[0]["procurement_reference"]):
                ans = answer_question(question, order, select_facts=self.blocked)
                self.assertIn(ans.status, statuses)
                self.assertFalse(ans.rows or ans.facts or ans.highlights or ans.evidence)
                self.assertTrue(ans.explanation)
        self.blocked.assert_not_called()

    def test_complete_names_before_the_metric_or_date(self):
        for question, numbers, field in (
            ("Centrul pentru Invatare 2019, care sunt valorile totale?", [1, 3], "amount_total"),
            (f"Pentru {self.buyer}, câte topuri apar în T3 2026?", [3], "quantity"),
            ("Delta Verde a cumpărat câte topuri?", [2], "quantity"),
            ("Cât a plătit Delta Verde Vest pe top?", [4], "sale_unit_price"),
            (f"Care sunt totalurile pentru Delta Verde și {self.buyer}?", [1, 2, 3], "amount_total"),
            ("Ce preț pe top apare la Delta Verde pentru DA81000002?", [2], "sale_unit_price"),
        ):
            self.check_scope(question, numbers, field)

    def test_no_partial_or_unresolved_institution_becomes_all_purchases(self):
        for question in (
            "Gamma Albastru, cât a plătit în total?",
            "Gamma Albastru a cumpărat câte topuri?",
            "Cât a plătit Gamma Albastru în total?",
            "La Delta Verde Est care e prețul pe top?",
            "Ce totaluri au Delta Verde și Gamma Albastru?",
            "Ce preț pe top apare pentru Delta Verde Vest 2?",
            "Ce valoare totală apare la Delta Verde pentru DA81000001?",
        ):
            self.check_empty(question, ("no_match", "needs_clarification"))

    def test_homonyms_are_ambiguous_before_the_metric(self):
        self.cards[0]["authority_id"] = "school1"
        self.cards[2]["authority_id"] = "school2"
        self.check_empty(f"La {self.buyer}, care sunt valorile totale?")
        self.check_scope(f"La {self.buyer}, câte topuri apar în DA81000003?", [3], "quantity")

    def test_per_record_values_must_not_be_summed(self):
        self.check_scope("Care e valoarea totală pentru fiecare dintre cele patru fișe?",
                         [1, 2, 3, 4], "amount_total")
        self.check_scope("Arată separat totalul pentru DA81000001 și DA81000003.", [1, 3], "amount_total")

    def test_explicit_total_for_one_buyer_uses_only_that_buyers_rows(self):
        for cards in (self.cards, self.cards[::-1]):
            ans = answer_question(f"Cât a plătit în total {self.buyer}?", cards)
            self.assertEqual(ans.status, "ok")
            self.assertEqual(ans.highlights[0].id, "comparison.spend_sum")
            self.assertEqual(set(ans.highlights[0].evidence_ids), {"DA81000001.total", "DA81000003.total"})
            self.assertIn("273,52 RON", ans.highlights[0].text)
            self.assertEqual(sum(r.amount_total for r in ans.rows), Decimal("273.52"))

    def test_named_purchases_cannot_disappear_behind_a_money_filter(self):
        for query in ("Suma totală pentru DA81000001 și DA81000002 sub 136,70 lei?",
                      "Câte topuri s-au cumpărat în total în DA81000001 și DA81000002 peste 136,70 lei?",
                      "Care e prețul pe top în DA81000001 și DA81000002 la 10,51 lei/top?"):
            self.check_empty(query, ("no_match",))
        self.check_empty("Suma totală pentru Delta Verde și Delta Verde Vest sub 137 lei?", ("no_match",))
        self.check_empty("Suma totală pentru Delta Verde și Delta Verde Vest în T3 2026?", ("no_match",))

    def test_money_filter_never_turns_unsupported_statistics_into_lookups(self):
        for q in ("Care este media prețurilor pe top sub 15 lei?",
                  "Ce preț median pe top apare la mai puțin de 15 lei/top?",
                  "Cu ce procent diferă prețurile de vânzare sub 14 lei?",
                  "Care e media ponderată a prețurilor pentru achizițiile sub 150 lei?",
                  "Care e diferența de preț pe top între toate cele patru fișe?"):
            self.check_empty(q)

    def test_filtered_rank_keeps_the_requested_metric_and_direction(self):
        for q, winner in (("Cine a plătit cel mai mult pe top sub 10,54 lei?", "DA81000003"),
                          ("Care este cel mai mic preț pe top peste 10,51 lei?", "DA81000002")):
            for cards in (self.cards, self.cards[::-1]):
                with self.subTest(q=q):
                    a = answer_question(q, cards)
                    self.assertEqual(a.status, "ok")
                    self.assertEqual(a.highlights[0].id, "comparison.unit_price")
                    self.assertTrue(a.highlights[0].text.startswith(winner + " "))
                    self.assertEqual(len(a.rows), 3)
                    self.assertEqual(len(a.highlights[0].evidence_ids), 3)

    def test_filter_gaps_cannot_create_a_winner(self):
        for question in ("Cine are prețul pe top cel mai mic între achizițiile sub 140 lei?",
                         "Care este cel mai mare total pentru achizițiile sub 140 lei?",
                         "Care este cel mai mic preț pe top sub 12 lei?"):
            cards = [purchase(i) for i in (1, 2, 3)]
            cards[0]["amount_total" if "140" in question else "sale_unit_price"] = None
            self.check_empty(question, ("insufficient_evidence",), cards)

    def test_other_date_bases_cannot_be_substituted_by_award_dates(self):
        for qualifier in ("publicate în T3 2026", "finalizate în 2026", "după data publicării în 2026",
                          "din semestrul II 2026", "din luna mai"):
            self.check_empty(f"Care e suma totală a achizițiilor {qualifier}?")

    def test_quantity_comparisons_also_check_and_cite_specifications(self):
        for question in ("Care e raportul cantităților?", "Cu cât diferă cantitățile?"):
            for key, value in (("grammage_gsm", 90), ("paper_size", "A3"), ("sheets_per_ream", 250)):
                pair = [purchase(2), purchase(4)]
                pair[1][key] = value
                self.check_empty(question, cards=pair)
            pair = [purchase(5), purchase(6)]
            pair[0]["grammage_gsm"] = None
            self.assertEqual(answer_question(question, pair).status, "insufficient_evidence")
        for card in self.cards[:2]:
            source = card["evidence"][1]
            fields = ["paper_size", "grammage_gsm", "sheets_per_ream"]
            source["fields"] = [f for f in source["fields"] if f not in fields]
            card["evidence"].append(dict(source, id=source["id"]+".spec", url=source["url"]+"/spec",
                                         fields=fields))
        for question in ("Cu cât diferă cantitățile?", "Câte topuri s-au cumpărat în total?"):
            result = answer_question(question, self.cards[:2])
            self.assertEqual(result.status, "ok")
            self.assertEqual(set(result.highlights[0].evidence_ids),
                             {e["id"] for c in self.cards[:2] for e in c["evidence"][1:]})
