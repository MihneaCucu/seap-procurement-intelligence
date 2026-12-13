"""Boundary checks for numeric facts, source ownership and the optional ranker."""
from copy import deepcopy
from decimal import Decimal, localcontext
import json
import unittest
from unittest.mock import Mock, patch

from rag.answer import answer_question
from rag.ollama_selector import OllamaFactSelector
from rag.tests.test_unseen_answers import purchase


class EvidenceBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.pair = [purchase(7), purchase(8)]

    def test_external_decimal_precision_cannot_change_arithmetic(self):
        with localcontext() as ctx:
            ctx.prec = 3
            summed = answer_question("Care este suma totală pentru ambele achiziții?", self.pair)
            self.assertEqual(summed.status, "ok")
            self.assertIn("274,95 RON", summed.highlights[0].text)
            self.assertEqual(ctx.prec, 3)
            self.assertFalse(any(ctx.flags.values()))

    def test_rounded_product_cannot_certify_an_incorrect_equation(self):
        self.pair[0].update(amount_total="1", sale_unit_price="1." + "0" * 29 + "1", quantity="1")
        result = answer_question("Arată calculul totalului.", self.pair[:1])
        self.assertEqual(result.status, "insufficient_evidence")
        self.assertIsNone(result.rows[0].sale_unit_price)
        self.assertIsNone(result.rows[0].quantity)
        self.assertEqual(result.rows[0].amount_total, Decimal(1))
        self.assertFalse(result.highlights)

    def test_long_decimal_sum_and_difference_do_not_lose_small_terms(self):
        for card, value in zip(self.pair, ("1234567890123456789012.123456", "0.0000001")):
            card.update(amount_total=value, quantity="1", sale_unit_price=value)
        for cards in (self.pair, self.pair[::-1]):
            total = answer_question("Care e suma totală pentru ambele achiziții?", cards)
            self.assertIn("1234567890123456789012,1234561 RON", total.highlights[0].text)
            diff = answer_question("Cu cât diferă prețurile pe top?", cards)
            self.assertIn("1234567890123456789012,1234559 RON/top", diff.highlights[0].text)

    def test_value_labels_must_be_text_not_extra_amounts_or_structures(self):
        for key, value in (("unit", []), ("unit", True), ("unit", "top 100 lei"),
                           ("unit", "top\nRON"), ("currency", 1), ("currency", ["RON"])):
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                answer_question("Detalii.", [{**self.pair[0], key: value}])

    def test_opaque_id_cannot_have_two_owners_even_after_da_selection(self):
        for card in self.pair:
            card["evidence"][1].update(id="shared", procurement_reference=card["procurement_reference"])
        for cards in (self.pair, self.pair[::-1]):
            answer = answer_question("Cât a costat un top în DA81000007?", cards)
            self.assertEqual(answer.status, "insufficient_evidence")
            self.assertFalse(answer.highlights)
            self.assertIsNone(answer.rows[0].sale_unit_price)
            self.assertEqual({e.id for e in answer.evidence}, {"DA81000007.total"})

    def test_conflicting_da_cannot_be_hidden_by_money_or_date(self):
        first, second = self.pair
        first.update(transaction_date="2026-07-01", date_basis="award_date")
        second = deepcopy(first)
        second.update(transaction_date="2026-06-30", amount_total="100.00", quantity="10", sale_unit_price="10")
        for q in ("Cine a plătit 100 de lei?", "Ce valoare totală apare în T3 2026?"):
            with self.subTest(q=q), self.assertRaisesRegex(ValueError, "referință DA"):
                answer_question(q, [first, second])

    def test_resource_identifier_must_match_the_cited_export(self):
        source = self.pair[0]["evidence"][0]
        source.update(resource_id="00000000-0000-0000-0000-000000000001",
                      url="https://data.gov.ro/dataset/demo/resource/00000000-0000-0000-0000-000000000002")
        r = answer_question("Totalul din DA81000007?", self.pair)
        self.assertEqual(r.status, "insufficient_evidence")
        self.assertIsNone(r.rows[0].amount_total)
        self.assertFalse(r.highlights)
        self.assertNotIn(source["id"], {e.id for e in r.evidence})

    def test_same_resource_row_at_two_urls_is_still_one_source(self):
        resource = "00000000-0000-0000-0000-000000000012"
        for c, name in zip(self.pair, ("slug", "alternative")):
            c["evidence"][0].update(resource_id=resource, source_row_number=7,
                                    url=f"https://data.gov.ro/dataset/{name}/resource/{resource}")
        result = answer_question("Care e suma totală pentru ambele achiziții?", self.pair)
        self.assertEqual(result.status, "insufficient_evidence")
        self.assertFalse(result.highlights)
        self.assertTrue(all(r.amount_total is None for r in result.rows))


class ModelBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.pair = [purchase(7), purchase(8)]
        self.q = "Care e prețul de vânzare mai mare pe top?"

    def assert_fallback(self, selector):
        original = deepcopy(self.pair)
        local = answer_question(self.q, self.pair)
        actual = answer_question(self.q, self.pair, select_facts=selector)
        self.assertEqual(actual.status, "model_unavailable")
        self.assertEqual(actual.highlights, local.highlights)
        self.assertEqual(actual.facts, local.facts)
        self.assertEqual(actual.rows, local.rows)
        self.assertEqual(actual.evidence, local.evidence)
        self.assertEqual(original, self.pair)

    def test_callback_failure_is_contained_at_selector_boundary(self):
        for exc in (KeyError("missing"), IndexError(), TypeError(), TimeoutError(), ConnectionError()):
            with self.subTest(exc=exc):
                self.assert_fallback(Mock(side_effect=exc))

    def test_multiple_custom_selections_for_multi_purchase_price_only_are_invalid(self):
        self.pair.append(purchase(9))
        self.assert_fallback(Mock(return_value=["comparison.unit_price", "DA81000007.sale_unit_price"]))

    @patch("rag.ollama_selector.HTTPConnection")
    def test_malformed_local_replies_preserve_the_offline_answer(self, connection):
        client = connection.return_value
        response = client.getresponse.return_value.__enter__.return_value
        response.status = 200
        ok = '{"choices":["1"]}'
        payload = {"done": True, "message": {"content": ok}}
        for body in (
            {**payload, "done": False}, {**payload, "done_reason": "length"}, {**payload, "error": "failed"},
            [], None, {"done": True, "message": None},
            *({**payload, "message": {"content": text}} for text in
              ('{"choices":["9"],"choices":["1"]}', '{"choices":["1","1"]}', '{"choices":[1]}',
               '{"choices":[]}', '{"choices":["999"]}', '{"choices":["1"],"amount":"99.99"}',
               '{"choices":[null]}', '{"choices":"1"}', "not json")),
        ):
            with self.subTest(body=body):
                response.read.return_value = json.dumps(body).encode()
                self.assert_fallback(OllamaFactSelector())
        self.assertEqual(client.close.call_count, client.request.call_count)

    @patch("rag.ollama_selector.HTTPConnection")
    def test_repeated_aliases_are_rejected_by_the_selector_itself(self, connection):
        response = connection.return_value.getresponse.return_value.__enter__.return_value
        response.status = 200
        response.read.return_value = b'{"done":true,"message":{"content":"{\\"choices\\":[\\"1\\",\\"1\\"]}"}}'
        facts = answer_question(self.q, self.pair).facts
        with self.assertRaises(RuntimeError):
            OllamaFactSelector()(self.q, facts)


class CalculationCitationsTests(unittest.TestCase):
    def setUp(self):
        self.pair = [purchase(6), purchase(5)]

    def test_tied_extrema_do_not_change_precision_when_reordered(self):
        for card, zeros in zip(self.pair, ("000", "")):
            card.update(sale_unit_price="10.95" + zeros, amount_total="142.35" + zeros)
        for measure in ("preț pe top", "total"):
            for direction in ("mare", "mic"):
                q = f"Care e cel mai {direction} {measure}?"
                with self.subTest(question=q):
                    a, b = [answer_question(q, seq) for seq in (self.pair, self.pair[::-1])]
                    self.assertEqual(a.status, "ok")
                    self.assertIn("egalitate", a.highlights[0].text)
                    self.assertEqual(a.highlights[0].text, b.highlights[0].text)
                    self.assertEqual([str(r.sale_unit_price) for r in a.rows], ["10.95000", "10.95"])

    def test_sum_and_price_lookups_keep_separately_sourced_paper_conditions(self):
        for card in self.pair:
            source = card["evidence"][1]
            source["fields"].remove("grammage_gsm")
            card["evidence"].append(dict(source, id=source["id"]+".paper", url=source["url"]+"/paper",
                                         fields=["grammage_gsm"]))
        for seq in (self.pair, self.pair[::-1]):
            amount = answer_question("Care este suma totală pentru toate achizițiile de 80 g?", seq)
            self.assertEqual(amount.status, "ok")
            self.assertEqual(set(amount.highlights[0].evidence_ids),
                             {c["evidence"][n]["id"] for n in (0, 2) for c in seq})
            prices = answer_question("Care este prețul pe top pentru hârtie de 80 g?", seq)
            self.assertEqual(prices.status, "ok")
            for h in prices.highlights:
                ref = h.id.split(".")[0]
                self.assertEqual(set(h.evidence_ids), {ref+".price", ref+".price.paper"})
                self.assertIn(h, prices.facts)

    def test_sum_condition_includes_proof_of_price_only_for_retained_records(self):
        q = "Care e suma totală pentru achizițiile cu prețul pe top sub 10,57 lei?"
        a = answer_question(q, [*self.pair, purchase(7)])
        self.assertEqual(a.status, "ok")
        supported = {e["id"] for c in self.pair for e in c["evidence"]}
        self.assertEqual(set(a.highlights[0].evidence_ids), supported)
        self.assertEqual({e.id for e in a.evidence}, supported)
        self.assertIn(a.highlights[0], a.facts)
        b = answer_question("Care sunt prețurile pe top din achizițiile cu totalul sub 150 lei?", self.pair)
        self.assertEqual(b.status, "ok")
        for h in b.highlights:
            ref = h.id.split(".")[0]
            self.assertEqual(set(h.evidence_ids), {ref+".price", ref+".total"})
