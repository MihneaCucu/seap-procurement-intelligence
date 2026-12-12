"""Regression tests for the answer evaluation, without a model server."""

from dataclasses import replace
from decimal import Decimal
import unittest

from rag.answer import Answer, Evidence, Fact, PriceRow
from rag.benchmark_local import Case, SCREENING_CASES, candidate_facts
from rag.evaluate_answers import EXPECTED_ROWS, LOCATIONS, check_answer, evaluate


class EvaluationTests(unittest.TestCase):
    def test_all_questions_through_answer_layer(self):
        results = evaluate()
        self.assertEqual(len(results), 24)
        for result in results:
            with self.subTest(question=result["question"]):
                self.assertEqual(result["errors"], [])
                self.assertEqual(result["selector_calls"], 0)

    def test_selector_failure_is_visible_even_when_local_calculation_is_correct(self):
        def unavailable(*_):
            raise RuntimeError("offline")

        results = evaluate(unavailable)
        failures = [r for r in results if r["errors"]]
        self.assertEqual(len(failures), 3)
        for failure in failures:
            self.assertEqual(failure["selector_calls"], 1)
            self.assertEqual(failure["errors"], ["model_unavailable"])

    def test_correct_fact_id_alone_is_insufficient(self):
        case = Case("Prețul pe top în DA40892403?", "DA40892403.sale_unit_price")
        fact = Fact(case.expected, "DA40892403 — preț de vânzare 11,95 RON/top.", ("DA40892403.sicap",))
        source = Evidence("DA40892403.sicap", "https://www.e-licitatie.ro/pub/direct-acquisition/view/122694841",
                          frozenset({"sale_unit_price", "unit", "currency"}))
        answer = Answer("ok", "", rows=(EXPECTED_ROWS["DA40892403"],), highlights=(fact,), evidence=(source,))
        self.assertEqual(check_answer(case, answer), [])
        for faulty in (
            replace(answer, highlights=(replace(fact, text=fact.text.replace("11,95", "12,20")),)),
            replace(answer, highlights=(replace(fact, evidence_ids=("DA40953191.sicap",)),)),
            replace(answer, evidence=(replace(source, url=source.url.replace("122694841", "122760109")),)),
            replace(answer, evidence=()),
        ):
            with self.subTest(answer=faulty):
                self.assertTrue(check_answer(case, faulty))

    def test_correct_first_highlight_cannot_hide_a_broken_secondary_citation(self):
        case = SCREENING_CASES[0]
        lead = next(f for f in candidate_facts() if f.id == case.expected)
        sources = tuple(Evidence(key, LOCATIONS[key][0], frozenset()) for key in lead.evidence_ids)
        invalid = Fact("other", "Altă valoare", ("unresolved",))
        answer = Answer("ok", "", facts=(lead, invalid), highlights=(lead,), evidence=sources)
        self.assertIn("unresolved citation", check_answer(case, answer))

    def test_secondary_facts_require_correct_text_and_support_even_when_sources_resolve(self):
        case = SCREENING_CASES[0]
        facts = {f.id: f for f in candidate_facts()}
        lead, ratio = facts[case.expected], facts["comparison.quantity"]
        sources = tuple(Evidence(k, url, frozenset(), source_sheet=sheet, source_row_number=row)
                        for k, (url, sheet, row) in LOCATIONS.items())
        for wrong in (replace(ratio, text="Raportul este de 999 de ori."),
                      replace(ratio, evidence_ids=("DA40892403.export",)),
                      replace(ratio, id="unknown")):
            for field in ("highlights", "facts"):
                with self.subTest(field=field, wrong=wrong):
                    answer = Answer("ok", "", rows=(EXPECTED_ROWS["DA40892403"], EXPECTED_ROWS["DA40953191"]),
                                    highlights=(lead, ratio), facts=(lead, ratio), evidence=sources)
                    self.assertEqual(check_answer(case, answer), [])
                    self.assertTrue(check_answer(case, replace(answer, **{field: (lead, wrong)})))

    def test_table_is_checked_independently_of_text_and_citations(self):
        case = Case("Prețul pe top în DA40892403?", "DA40892403.sale_unit_price")
        fact = next(f for f in candidate_facts() if f.id == case.expected)
        source = Evidence("DA40892403.sicap", LOCATIONS["DA40892403.sicap"][0], frozenset())
        row = PriceRow("DA40892403", "RON", Decimal("23900"), Decimal("2000"), "top",
                       Decimal("11.95"), Decimal("12.20"))
        answer = Answer("ok", "", rows=(row,), highlights=(fact,), evidence=(source,))
        self.assertEqual(check_answer(case, answer), [])
        for rows in ((), (row, row), (replace(row, sale_unit_price=Decimal("999")),),
                     (replace(row, quantity=None),), (replace(row, currency="EUR"),),
                     (row, replace(row, procurement_reference="DA40953191"))):
            with self.subTest(rows=rows):
                self.assertTrue(check_answer(case, replace(answer, rows=rows)))
