from copy import deepcopy
import unittest

from rag.answer import answer_question
from rag.retrieve import load_cards, retrieve


def ids(question, **kwargs):
    return [hit.id for hit in retrieve(question, **kwargs).hits]


class SearchTest(unittest.TestCase):
    def test_exact_reference_in_any_spelling(self):
        for question in ("Cât a costat DA40953191?", "detalii da 40953191", "DA-40953191"):
            with self.subTest(question=question):
                self.assertEqual(ids(question), ["DA40953191"])

    def test_unknown_reference_returns_nothing(self):
        self.assertEqual(ids("Cât a costat DA1?"), [])

    def test_excluded_reference_is_not_a_lookup(self):
        self.assertEqual(ids("suma totală fără DA40737840"), ["DA40892403", "DA40953191"])

    def test_diacritics_and_inflection_do_not_change_results(self):
        with_marks = retrieve("hârtia spitalului din Târgoviște").hits
        self.assertEqual([h.id for h in with_marks], ids("hartie spital Targoviste"))
        self.assertEqual(with_marks[0].id, "DA40892403")

    def test_question_words_alone_keep_every_card(self):
        self.assertEqual(len(ids("Care a avut prețul mai mic pe top?")), 3)

    def test_unrelated_product_returns_nothing(self):
        self.assertEqual(ids("cartuș toner"), [])
        self.assertEqual(ids("   "), [])

    def test_hits_carry_evidence_and_the_unchanged_card(self):
        hit = retrieve("DA40892403").hits[0]
        self.assertEqual(hit.record, load_cards()[0])
        self.assertEqual([e["id"] for e in hit.evidence], ["DA40892403.export", "DA40892403.sicap"])

    def test_limit_and_invalid_input(self):
        self.assertEqual(len(ids("hârtie", limit=1)), 1)
        with self.assertRaises(ValueError):
            retrieve("hârtie", limit=0)
        with self.assertRaises(ValueError):
            retrieve("hârtie", records=[{"title": "x"}])


class FilterTest(unittest.TestCase):
    def setUp(self):
        self.cards = load_cards()
        other = deepcopy(self.cards[0])
        other.update(procurement_reference="DA90", grammage_gsm=90)
        other["evidence"] = [{**item, "id": item["id"].replace("DA40892403", "DA90")} for item in other["evidence"]]
        self.cards.append(other)

    def test_documented_other_grammage_is_excluded(self):
        result = retrieve("hârtie A4 80 g/m²", records=self.cards)
        self.assertEqual(result.filters, {"paper_size": "A4", "grammage_gsm": 80})
        self.assertNotIn("DA90", [hit.id for hit in result.hits])

    def test_undocumented_specification_is_kept(self):
        self.assertIn("DA40737840", ids("hârtie 80 g", records=self.cards))

    def test_exact_reference_still_respects_filters(self):
        self.assertEqual(ids("DA90 la 80 g", records=self.cards), [])
        self.assertEqual(ids("DA90 la 90 g", records=self.cards), ["DA90"])

    def test_currency_and_unit_come_from_the_question(self):
        self.assertEqual(retrieve("prețul pe top în lei").filters, {"currency": "RON", "unit": "top"})
        self.assertEqual(retrieve("hârtie").filters, {})

    def test_explicit_filters_override_and_are_validated(self):
        self.assertEqual(ids("hârtie 80 g", filters={"grammage_gsm": 90}, records=self.cards[::3]), ["DA90"])
        with self.assertRaises(ValueError):
            retrieve("hârtie", {"gramaj": 80})


class AnswerIntegrationTest(unittest.TestCase):
    def answer(self, question):
        return answer_question(question, [hit.record for hit in retrieve(question).hits])

    def test_known_price_difference(self):
        result = self.answer("Compară prețul pe top la DA40892403 și DA40953191")
        self.assertEqual(result.status, "ok")
        self.assertIn("0,25 RON/top", result.highlights[0].text)

    def test_missing_unit_price_is_reported(self):
        self.assertEqual(self.answer("Cât a costat un top în DA40737840?").status, "insufficient_evidence")

    def test_no_results(self):
        self.assertEqual(self.answer("cartuș toner").status, "no_match")

    def test_unsupported_requests_reach_the_answer_layer(self):
        for question in ("Cât a costat un top în euro?", "Care e prețul mediu pe top?"):
            with self.subTest(question=question):
                self.assertEqual(self.answer(question).status, "needs_clarification")


if __name__ == "__main__":
    unittest.main()
