"""The evaluator itself: fixed set shape, and that a wrong expectation is reported as a failure."""

import unittest

from rag.evaluate import TARGETS, evaluate, load_cases, summary


class EvaluateTest(unittest.TestCase):
    def test_test_set_matches_the_planned_sizes(self):
        cases = load_cases("test")
        self.assertEqual(len({case["id"] for case in cases}), len(cases))
        for kind, (_, total) in TARGETS.items():
            self.assertEqual(sum(case["kind"] == kind for case in cases), total, kind)

    def test_dev_and_test_questions_do_not_overlap(self):
        test = {case["question"] for case in load_cases("test")}
        self.assertFalse(test & {case["question"] for case in load_cases("dev")})

    def test_correct_expectations_pass(self):
        search, numeric = evaluate([
            {"id": "a", "kind": "search", "question": "detalii despre DA40892403", "relevant": ["DA40892403"]},
            {"id": "b", "kind": "numeric", "question": "Care este valoarea totală a achiziției DA40892403?",
             "rows": {"DA40892403": {"amount_total": "23900"}}, "currency": "RON", "sources": ["DA40892403.export"]},
        ])
        self.assertTrue(search.passed and search.top1, search.reason)
        self.assertTrue(numeric.passed, numeric.reason)

    def test_wrong_value_wrong_source_and_wrong_card_fail(self):
        wrong_value, wrong_source, wrong_card = evaluate([
            {"id": "a", "kind": "numeric", "question": "Care este valoarea totală a achiziției DA40892403?",
             "rows": {"DA40892403": {"amount_total": "23901"}}, "currency": "RON", "sources": ["DA40892403.export"]},
            {"id": "b", "kind": "numeric", "question": "Care este valoarea totală a achiziției DA40892403?",
             "rows": {"DA40892403": {"amount_total": "23900"}}, "currency": "RON", "sources": ["DA40953191.export"]},
            {"id": "c", "kind": "search", "question": "detalii despre DA40892403", "relevant": ["DA40953191"]},
        ])
        self.assertFalse(wrong_value.passed)
        self.assertIn("23901", wrong_value.reason)
        self.assertFalse(wrong_source.passed)
        self.assertIn("DA40953191.export", wrong_source.reason)
        self.assertFalse(wrong_card.passed)

    def test_summary_compares_with_the_targets(self):
        outcomes = evaluate([case for case in load_cases("test") if case["kind"] == "integration"])
        (line,) = summary(outcomes)
        self.assertEqual((line["total"], line["target"]), (3, 3))


if __name__ == "__main__":
    unittest.main()
