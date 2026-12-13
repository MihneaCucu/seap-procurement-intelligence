"""A condition can select records without specifying the requested calculation."""
from unittest import TestCase
from unittest.mock import Mock

from rag.answer import answer_question
from rag.tests.test_unseen_answers import purchase


class OperationTests(TestCase):
    def setUp(self):
        self.cards = [purchase(1), purchase(2), purchase(3)]

    def reject(self, question):
        for batch in (self.cards, self.cards[::-1]):
            with self.subTest(question=question, first=batch[0]["procurement_reference"]):
                selector = Mock()
                result = answer_question(question, batch, select_facts=selector)
                self.assertEqual(result.status, "needs_clarification")
                self.assertTrue(result.explanation)
                self.assertFalse(result.rows or result.facts or result.highlights or result.evidence)
                selector.assert_not_called()

    def test_request_to_count_is_not_a_filtered_list_or_a_sum(self):
        for subject in ("Câte fișe", "Câte dintre aceste achiziții", "Câți cumpărători",
                        "Câte achiziții", "Câte înregistrări"):
            self.reject(f"{subject} au valoarea totală de cel mult 136,76 lei?")
        for question in ("Care este numărul achizițiilor cu un total sub 200 lei?",
                         "Numără fișele cu preț unitar peste 10 lei.",
                         "Care este numărul total de instituții cu un preț pe top de minimum 10 lei?"):
            self.reject(question)

    def test_aggregate_by_group_is_not_an_extreme_of_individual_rows(self):
        for preface in ("Dacă adunăm pe instituții", "Dacă le grupăm după cumpărător",
                        "Dacă le grupăm în funcție de autoritate", "Dacă facem totalul per cumpărător"):
            self.reject(f"{preface}, cine are cel mai mic total?")
        self.reject("Cine are cel mai mare total dacă le grupăm pe autorități?")

    def test_filtered_sum_verb_uses_exactly_the_qualifying_records_and_sources(self):
        for verb in ("însumează", "totalizează"):
            for batch in (self.cards, self.cards[::-1]):
                with self.subTest(verb=verb, first=batch[0]["procurement_reference"]):
                    q = f"Cât {verb} fișele cu valoarea totală de cel puțin 136,76 lei?"
                    a = answer_question(q, batch)
                    self.assertEqual(a.status, "ok", a.explanation)
                    self.assertEqual(len(a.highlights), 1)
                    self.assertEqual(a.highlights[0].id, "comparison.spend_sum")
                    self.assertIn("273,65 RON", a.highlights[0].text)
                    self.assertEqual(set(a.highlights[0].evidence_ids), {"DA81000002.total", "DA81000003.total"})
                    self.assertEqual({r.procurement_reference for r in a.rows}, {"DA81000002", "DA81000003"})

    def test_sum_verbs_respect_units_and_do_not_add_prices(self):
        self.reject("Cât însumează prețurile pe top?")
        self.reject("Cât totalizează prețurile din catalog?")
        self.reject("Cât însumează valorile totale pentru fiecare achiziție?")
        a = answer_question("Câte topuri însumează cele trei achiziții?", self.cards)
        self.assertEqual(a.status, "ok", a.explanation)
        self.assertEqual(a.highlights[0].id, "comparison.quantity_sum")
        self.assertIn("39 topuri", a.highlights[0].text)

    def test_group_reference_without_external_qualifier_preserves_the_scope(self):
        for group in ("acest set de fișe", "această listă", "acest grup de achiziții", "acest lot"):
            for seq in (self.cards, self.cards[::-1]):
                with self.subTest(group=group, first=seq[0]["procurement_reference"]):
                    a = answer_question(f"Din {group}, ce achiziție are cel mai mic total?", seq)
                    self.assertEqual(a.status, "ok", a.explanation)
                    self.assertEqual(a.highlights[0].id, "comparison.amount_total")
                    self.assertTrue(a.highlights[0].text.startswith("DA81000001 "))
                    self.assertEqual(set(a.highlights[0].evidence_ids),
                                     {f"DA8100000{i}.total" for i in (1, 2, 3)})
        self.reject("Din acest grup regional Iași, care achiziție are cel mai mic total?")
        self.reject("Din acest lot, care achiziție are cel mai mic total la Casa din Nord?")

    def test_supported_quantity_and_per_record_questions_stay_distinct(self):
        a = answer_question("Câte topuri apar în fiecare achiziție?", self.cards)
        self.assertEqual(a.status, "ok")
        self.assertEqual({h.id for h in a.highlights}, {f"DA8100000{i}.quantity" for i in (1, 2, 3)})
        b = answer_question("Ce valori totale sunt de cel puțin 136,76 lei?", self.cards)
        self.assertEqual(b.status, "ok")
        self.assertEqual({h.id for h in b.highlights}, {f"DA8100000{i}.amount_total" for i in (2, 3)})

    def test_price_condition_does_not_make_prices_themselves_additive(self):
        for what in ("prețurile unitare", "prețurile de vânzare", "prețurile din catalog"):
            self.reject(f"Cât însumează {what} peste 10 lei?")
            self.reject(f"Cu cât totalizează {what} peste 10 lei din aceste achiziții?")
        self.reject("Cât totalizează economiile pentru toate achizițiile?")
        self.reject("Cât însumează facturile de peste 100 lei?")

    def test_mixed_requests_must_not_silently_pick_one_measure(self):
        self.reject("Cât însumează topurile și valorile totale?")
        self.reject("Cât totalizează sumele și cantitățile?")
        self.reject("Însumați prețurile unitare și totalurile.")

    def test_spending_sum_based_on_price_needs_both_sources_for_each_match(self):
        for batch in (self.cards, self.cards[::-1]):
            a = answer_question("Cât însumează achizițiile la prețul de vânzare peste 10,51 lei?", batch)
            self.assertEqual(a.status, "ok", a.explanation)
            self.assertEqual(a.highlights[0].id, "comparison.spend_sum")
            self.assertIn("273,65 RON", a.highlights[0].text)
            self.assertEqual(set(a.highlights[0].evidence_ids),
                             {f"DA8100000{i}.{kind}" for i in [2, 3] for kind in ("price", "total")})
