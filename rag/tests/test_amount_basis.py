"""Different financial fields can agree numerically without sharing evidence."""
from unittest import TestCase
from unittest.mock import Mock

from rag.answer import answer_question
from rag.tests.test_unseen_answers import purchase


class AmountBasisTests(TestCase):
    def test_published_amount_does_not_prove_other_amounts(self):
        for question in (
            "Ce sumă era estimată la DA81000001?",
            "Care e bugetul total pentru DA81000001?",
            "Ce sumă era prevăzută pentru DA81000001?",
            "Ce sumă apare pe factură la DA81000001?",
            "Câte topuri apar pe factura de 136,63 lei?",
            "Ce sumă a fost virată pentru DA81000001?",
            "Ce sumă a fost decontată pentru DA81000001?",
            "Care este suma transferată pentru DA81000001?",
            "Care este suma din extrasul de cont la DA81000001?",
            "Ce sumă apare în ordinul de plată pentru DA81000001?",
            "Care este suma efectiv plătită pentru DA81000001?",
            "Ce total apare dacă valoarea estimată este peste 100 lei?",
            "Care e prețul estimat pe top pentru DA81000001?",
        ):
            with self.subTest(question=question):
                selector = Mock()
                a = answer_question(question, [purchase(1)], select_facts=selector)
                self.assertIn(a.status, ("needs_clarification", "insufficient_evidence"))
                self.assertFalse(a.rows or a.facts or a.evidence or a.highlights)
                selector.assert_not_called()

    def test_settled_amount_requires_payment_evidence(self):
        for question in (
            "Cât a fost suma achitată pentru DA81000001?",
            "Ce total a achitat instituția pentru DA81000001?",
            "Care este valoarea neachitată pentru DA81000001?",
            "Ce sumă apare la DA81000001 dacă plata a fost efectuată?",
        ):
            with self.subTest(question=question):
                answer = answer_question(question, [purchase(1)])
                self.assertEqual(answer.status, "needs_clarification")
                self.assertIn("plata efectivă", answer.explanation)
                self.assertFalse(answer.rows or answer.facts or answer.evidence or answer.highlights)

    def test_awarded_amount_is_distinct_from_estimate(self):
        a = answer_question("Ce valoare atribuită apare pentru DA81000001?", [purchase(1)])
        self.assertEqual(a.status, "ok", a.explanation)
        self.assertEqual(a.highlights[0].evidence_ids, ("DA81000001.total",))

    def test_invoice_wording_limits_quantity_to_the_offer(self):
        a = answer_question("Câte topuri include factura DA81000001?", [purchase(1)])
        self.assertEqual(a.status, "ok", a.explanation)
        self.assertIn("cantitatea oferită", a.explanation)
        self.assertIn("Nu am o factură", a.explanation)
        self.assertEqual(a.highlights[0].evidence_ids, ("DA81000001.price",))

    def test_data_is_not_a_place_but_unknown_place_still_matters(self):
        cards = [purchase(1), purchase(2)]
        a = answer_question("Din datele pentru DA81000002, cât costă un top?", cards)
        self.assertEqual(a.status, "ok", a.explanation)
        self.assertEqual([x.id for x in a.highlights], ["DA81000002.sale_unit_price"])
        b = answer_question("Din datele pentru Iași, cât costă un top?", cards)
        self.assertFalse(b.rows or b.facts)

    def test_known_buyer_name_is_not_a_requested_field(self):
        buyer = "Centrul pentru Studii Bugetare"
        a = answer_question(f"Care este suma totală pentru {buyer}?", [purchase(1, buyer), purchase(2)])
        self.assertEqual(a.status, "ok", a.explanation)
        self.assertEqual([x.id for x in a.highlights], ["DA81000001.amount_total"])


class ComparisonScopeTests(TestCase):
    def test_comparison_openings_keep_both_references_and_reject_unknown_places(self):
        cards = [purchase(1, "Biroul Central"), purchase(2, "Biroul Regional")]
        for batch in (cards, cards[::-1]):
            for query in (
                "La care dintre cele două achiziții a fost prețul pe top mai mic?",
                "La care fișă apare cel mai mic preț unitar?",
                "Față de Biroul Central, la Biroul Regional cu câți bani diferă prețul pe top?",
            ):
                with self.subTest(question=query):
                    a = answer_question(query, batch)
                    self.assertEqual(a.status, "ok", a.explanation)
                    self.assertTrue(a.highlights[0].text.startswith("DA81000001 "))
                    self.assertEqual(set(a.highlights[0].evidence_ids), {"DA81000001.price", "DA81000002.price"})
            for query in (
                "Față de Iași, la Biroul Regional cu cât diferă prețul pe top?",
                "La care dintre achizițiile din Iași apare cel mai mic preț pe top?",
                "La care dintre cele două achiziții din Iași a fost mai mic prețul pe top?",
            ):
                with self.subTest(question=query):
                    a = answer_question(query, batch)
                    self.assertFalse(a.rows or a.facts or a.evidence or a.highlights)
