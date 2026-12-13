"""Check what was actually asked before offering facts to a ranker."""
from unittest import TestCase
from unittest.mock import Mock

from rag.answer import answer_question
from rag.tests.test_unseen_answers import purchase


class RequestMeaningTests(TestCase):
    def setUp(self):
        self.buyer = "Atelierul Lunca"
        self.other = "Biroul de Arhivă"
        self.cards = [purchase(1, self.buyer), purchase(2, self.other), purchase(3, self.other)]

    def check(self, question, expected=None, field=None):
        for cards in (self.cards, self.cards[::-1]):
            with self.subTest(question=question, first=cards[0]["procurement_reference"]):
                selector = Mock()
                ans = answer_question(question, cards, select_facts=selector)
                if expected is None:
                    self.assertIn(ans.status, ("needs_clarification", "no_match"))
                    self.assertFalse(ans.rows or ans.facts or ans.highlights or ans.evidence)
                else:
                    self.assertEqual(ans.status, "ok", ans.explanation)
                    refs = {f"DA{81000000 + i}" for i in expected}
                    self.assertEqual({row.procurement_reference for row in ans.rows}, refs)
                    self.assertEqual({h.id for h in ans.highlights}, {f"{ref}.{field}" for ref in refs})
                selector.assert_not_called()

    def test_interrogative_preposition_can_introduce_a_metric(self):
        for word, field in (("sumă", "amount_total"), ("valoare totală", "amount_total"),
                            ("cantitate", "quantity"), ("preț pe top", "sale_unit_price")):
            self.check(f"{self.buyer}, la ce {word} s-a ajuns?", [1], field)
            self.check(f"La ce {word} s-a ajuns la {self.buyer}?", [1], field)
            self.check(f"La ce {word} s-a ajuns la Casa Pădurii?")
        self.check("La ce instituție se referă totalul?")

    def test_unresolved_subject_must_not_mean_every_buyer(self):
        for template in ("Ce preț pe top are {}?", "Ce valori totale au {}?",
                         "Care este suma totală raportată de {}?",
                         "Care este totalul înregistrat de către {}?",
                         "Cât a plătit în total {}?"):
            self.check(template.format("Casa Pădurii"))
            self.check(template.format(self.buyer), [1],
                       "sale_unit_price" if "top" in template else "amount_total")

    def test_partially_resolved_lists_and_branch_qualifiers(self):
        for who in ("DA81000001 și Casa Pădurii", "DA81000001 sau Casa Pădurii",
                    f"{self.buyer}, sucursala Est", f"{self.buyer}, filiala Vest",
                    f"{self.buyer}, punct de lucru Sud"):
            self.check(f"Ce totaluri au {who}?")
        self.check(f"Ce totaluri au {self.buyer} și {self.other}?", [1, 2, 3], "amount_total")
        self.check("Ce totaluri au DA81000001 și DA81000003?", [1, 3], "amount_total")

    def test_superlatives_without_a_supported_objective_are_not_minima(self):
        for attribute in ("cel mai recent", "cel mai frecvent", "cel mai avantajos",
                          "cel mai apropiat", "primul", "ultimul"):
            self.check(f"Care este {attribute} preț pe top?")
        self.check("Care este suma totală și cea mai mare cantitate?")
        self.check("Care este cea mai mică cantitate?")

    def test_unsupported_grouping_cannot_be_a_single_sum_or_individual_rows(self):
        for basis in ("pe instituții", "pentru fiecare autoritate", "pe an", "pe trimestre",
                      "pe furnizor", "pentru fiecare cod CPV"):
            self.check(f"Care este suma totală {basis}?")
        self.check("Care sunt totalurile fiecărui furnizor?")
        self.check("Care este suma totală pentru fiecare achiziție?", [1, 2, 3], "amount_total")

    def test_exclusion_wording_cannot_invert_the_requested_set(self):
        for verb in ("eliminăm", "eliminați", "omitem", "ignorăm"):
            self.check(f"Ce totaluri rămân dacă {verb} DA81000002?", [1, 3], "amount_total")

    def test_numeric_direction_is_explicit_for_price_and_total(self):
        for metric, field in (("preț pe top", "unit_price"), ("total", "amount_total")):
            for word, ref in (("redus", "DA81000001"), ("ridicat", "DA81000003")):
                for seq in (self.cards, self.cards[::-1]):
                    q = f"Care achiziție are cel mai {word} {metric}?"
                    with self.subTest(question=q, first=seq[0]["procurement_reference"]):
                        a = answer_question(q, seq)
                        self.assertEqual(a.status, "ok")
                        self.assertEqual(a.highlights[0].id, "comparison." + field)
                        self.assertTrue(a.highlights[0].text.startswith(ref + " "))
        self.check("Care este cel mai popular preț pe top?")

    def test_difference_requires_a_pair_and_must_not_return_a_simple_ranking(self):
        for question in ("Care este decalajul de preț pe top?",
                         "Care este ecartul dintre prețurile unitare?",
                         "Cu câți lei depășește un preț pe top celălalt preț?",
                         "Cu câți bani este mai ieftin un top?"):
            self.check(question)
            for pair in (self.cards[:2], self.cards[:2][::-1]):
                with self.subTest(question=question):
                    a = answer_question(question, pair)
                    self.assertEqual(a.status, "ok")
                    gap = a.highlights[0]
                    self.assertEqual(gap.id, "comparison.unit_price")
                    self.assertIn("0,01 RON/top", gap.text)
                    self.assertEqual(set(gap.evidence_ids), {"DA81000001.price", "DA81000002.price"})

    def test_unavailable_total_gap_or_subunit_filter_is_not_a_supported_extremum(self):
        self.check("Cu cât este mai mare totalul pe achiziție?")
        self.check("Cu câți lei este mai mică valoarea totală din DA81000001 față de DA81000002?")
        self.check("Ce prețuri pe top sunt sub 90 de bani?")
        self.check("Ce cantitate apare la prețul de 35 bani pe top?")
        self.check("Cine a plătit 10 lei și 50 de bani pe top?")

    def test_explicit_bani_difference_is_exact_and_keeps_ron_per_ream(self):
        pair = self.cards[:2]
        q = "Care este diferența de preț pe top în bani?"
        for price, total, expected in (("10.52", "136.76", "0,01 RON/top (1 ban/top)"),
                                       ("10.76", "139.88", "0,25 RON/top (25 de bani/top)"),
                                       ("10.513", "136.669", "0,003 RON/top (0,3 bani/top)")):
            pair[1].update(sale_unit_price=price, amount_total=total)
            with self.subTest(price=price):
                ans = answer_question(q, pair)
                self.assertEqual(ans.status, "ok")
                self.assertIn(expected, ans.highlights[0].text)
                self.assertEqual(len(ans.highlights[0].evidence_ids), 2)

    def test_unresolved_exclusion_or_subtraction_is_never_an_inclusion(self):
        for clause in ("exclusiv achiziția DA81000003", "în afara achiziției DA81000003",
                       "lăsând la o parte DA81000003", "după eliminarea DA81000003",
                       "dacă scădem DA81000003", "după excluderea sumei din DA81000003"):
            self.check(f"Ce totaluri rămân, {clause}?")

    def test_singular_sum_with_an_explicit_group_and_exclusions(self):
        q = "Care e suma pentru toate achizițiile cu excepția DA81000002?"
        for order in (self.cards, self.cards[::-1]):
            ans = answer_question(q, order)
            self.assertEqual(ans.status, "ok")
            self.assertEqual(ans.highlights[0].id, "comparison.spend_sum")
            self.assertEqual(set(ans.highlights[0].evidence_ids), {"DA81000001.total", "DA81000003.total"})
            self.assertIn("273,52 RON", ans.highlights[0].text)
        self.check("Care este suma pentru fiecare dintre cele trei achiziții?", [1, 2, 3], "amount_total")
