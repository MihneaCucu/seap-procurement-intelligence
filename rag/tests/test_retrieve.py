import unittest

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


if __name__ == "__main__":
    unittest.main()
