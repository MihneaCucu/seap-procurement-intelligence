"""build_corpus: rebuilds the reviewed pilot cards and reports repetitions/conflicts.

Most tests use rows rebuilt from the public fixtures. The last class reads the private
extract only when SEAP_CORPUS_DATA points to the unzipped seap-build-corpus archive.
"""

from copy import deepcopy
from datetime import date
from decimal import Decimal
import json
import os
from pathlib import Path
import tempfile
import unittest

from rag.answer import answer_question
from rag.corpus import (build_corpus, decimal_text, export_excerpt, load_inputs, main, money_text,
                        parse_spec, sicap_excerpt)
from rag.provenance import PILOT, conflicting_locations, mismatch


FIXTURES = Path(__file__).parent
PAIR = [json.loads(line) for line in (FIXTURES / "a4_pilot.jsonl").read_text(encoding="utf-8").splitlines()]
PARTIAL = json.loads((FIXTURES / "a4_export_only.jsonl").read_text(encoding="utf-8"))
RESOURCE = "57dc5b3c-137e-4566-ac7f-ab0fa5f38280"
URL = f"https://data.gov.ro/dataset/e8d22de4-f8ce-4b42-8561-98d2481ddef9/resource/{RESOURCE}"
URLS = {RESOURCE: URL}


def export_row(card, **changes):
    """An export row (schema of procurement_analysis_refined) carrying a fixture card's values."""
    source = next(e for e in card["evidence"] if e["kind"] == "seap_export")
    row = {
        "record_id": card["record_id"], "procurement_reference": card["procurement_reference"],
        "source_resource_id": source["resource_id"], "source_sheet": source["source_sheet"],
        "source_row_number": source["source_row_number"], "authority_id": "org-" + card["procurement_reference"],
        "authority_name": card["authority_name"], "cpv_code": card["cpv_code"], "title": card["title"],
        "amount_decimal": Decimal(card["amount_total"]), "currency_source": card["currency"],
        "transaction_date": date.fromisoformat(card["transaction_date"]), "date_basis": card["date_basis"],
        "source_year": 2026, "source_period": "t3", "exact_duplicate_of": None,
    }
    row.update(changes)
    return row


def sicap_row(card, **changes):
    source = next(e for e in card["evidence"] if e["kind"] == "sicap_page")
    row = {
        "record_id": card["record_id"], "procurement_reference": card["procurement_reference"],
        "source_url": source["url"], "product_description": "Hârtie A4, 80 g/m², 500 coli/top",
        "quantity_requested": Decimal(card["quantity"]), "quantity_offered": Decimal(card["quantity"]),
        "quantity_unit": card["unit"], "sale_unit_price_ron": Decimal(card["sale_unit_price"]),
        "catalog_unit_price_ron": Decimal(card["catalog_unit_price"]),
        "sale_total_ron": Decimal(card["amount_total"]), "result_status": "OFERTA ACCEPTATA",
    }
    row.update(changes)
    return row


def without_authority_id(cards):
    return [{k: v for k, v in c.items() if k != "authority_id"} for c in cards]


class FormattingTest(unittest.TestCase):
    def test_decimals_are_strings_without_float_rounding(self):
        self.assertEqual(decimal_text(Decimal("23900.000000")), "23900")
        self.assertEqual(decimal_text(Decimal("12.200000"), 2), "12.20")
        self.assertEqual(decimal_text(Decimal("0.123400"), 2), "0.1234")
        self.assertIsNone(decimal_text(None))
        self.assertEqual(money_text(Decimal("305.000000")), "305")
        self.assertEqual(money_text(Decimal("800.500000")), "800.50")

    def test_spec_from_sicap_description(self):
        self.assertEqual(parse_spec("Hârtie A4, 80 g/m², 500 coli/top"),
                         {"paper_size": "A4", "grammage_gsm": 80, "sheets_per_ream": 500})
        self.assertEqual(parse_spec("Hartie A3 90g/mp"),
                         {"paper_size": "A3", "grammage_gsm": 90, "sheets_per_ream": None})
        self.assertEqual(parse_spec(None), {"paper_size": None, "grammage_gsm": None, "sheets_per_ream": None})

    def test_generated_excerpts_match_the_reviewed_wording(self):
        # New cards get generated excerpts; for the pilot they must equal what was reviewed by hand.
        for card in PAIR:
            ref = card["procurement_reference"]
            with self.subTest(ref=ref):
                self.assertEqual(export_excerpt(export_row(card)), PILOT[ref]["seap_export"]["excerpt"])
                self.assertEqual(sicap_excerpt(sicap_row(card)), PILOT[ref]["sicap_page"]["excerpt"])


class BuildTest(unittest.TestCase):
    def setUp(self):
        self.targoviste, self.gorj = PAIR
        self.rows = [export_row(c) for c in PAIR]
        self.sicap = [sicap_row(c) for c in PAIR]
        self.eligible = {r["record_id"] for r in self.rows}

    def build(self, rows=None, eligible=None, sicap=None, kept=()):
        return build_corpus(self.rows if rows is None else rows,
                            self.eligible if eligible is None else eligible,
                            self.sicap if sicap is None else sicap, URLS, PILOT, kept)

    def test_rebuilds_the_reviewed_pair(self):
        cards, report = self.build()
        self.assertEqual(without_authority_id(cards), PAIR)
        self.assertEqual([c["authority_id"] for c in cards], ["org-DA40892403", "org-DA40953191"])
        self.assertFalse(any(r["conflicts"] for r in report.values()))

    def test_every_value_is_backed_by_reviewed_evidence(self):
        cards, _ = self.build()
        self.assertEqual(conflicting_locations(cards), set())
        for card in cards:
            claimed = {f for e in card["evidence"] for f in e["fields"]}
            for field in ("amount_total", "currency", "quantity", "unit", "sale_unit_price",
                          "catalog_unit_price", "paper_size", "grammage_gsm", "sheets_per_ream"):
                if card[field] is not None:
                    self.assertIn(field, claimed, f"{card['procurement_reference']}.{field}")
            for source in card["evidence"]:
                self.assertIsNone(mismatch(card, source))

    def test_exact_duplicate_is_a_repetition_not_a_conflict(self):
        duplicate = export_row(self.gorj, record_id="dup", source_row_number=206088,
                               exact_duplicate_of=self.gorj["record_id"])
        cards, report = self.build(rows=self.rows + [duplicate])
        self.assertEqual(without_authority_id(cards), PAIR)
        roles = [o["role"] for o in report["DA40953191"]["occurrences"]]
        self.assertEqual(roles, ["exact_duplicate", "selected"])
        self.assertEqual(report["DA40953191"]["conflicts"], [])

    def test_different_total_on_a_repeated_da_is_flagged(self):
        other = export_row(self.gorj, record_id="other", source_row_number=9, amount_decimal=Decimal("310"))
        _, report = self.build(rows=self.rows + [other], eligible=self.eligible | {"other"})
        self.assertEqual(report["DA40953191"]["occurrences"][0]["role"], "different_total")
        self.assertEqual(len(report["DA40953191"]["conflicts"]), 1)

    def build_new_da(self, export_changes=(), **sicap_changes):
        """A DA outside the reviewed pilot, so only the arithmetic checks can raise a conflict."""
        ids = {"procurement_reference": "DA1", "record_id": "r1"}
        row = export_row(self.gorj, **ids, source_row_number=5, **dict(export_changes))
        sicap = sicap_row(self.gorj, **ids, source_url="https://www.e-licitatie.ro/pub/direct-acquisition/view/1",
                          **sicap_changes)
        cards, report = build_corpus([row], {"r1"}, [sicap], URLS, PILOT)
        return cards, report["DA1"]["conflicts"]

    def test_new_da_with_consistent_values_has_no_conflict(self):
        cards, conflicts = self.build_new_da()
        self.assertEqual(conflicts, [])
        self.assertEqual(cards[0]["evidence"][0]["excerpt"],
                         "Sheet1, rândul 5, achiziția DA1. Exportul T3 2026 indică 305.00 RON.")

    def test_sicap_arithmetic_and_total_are_checked(self):
        _, conflicts = self.build_new_da(sale_unit_price_ron=Decimal("12.00"))
        self.assertEqual(len(conflicts), 1)  # 25 × 12.00 ≠ SICAP total 305
        _, conflicts = self.build_new_da(sale_unit_price_ron=Decimal("12.40"), sale_total_ron=Decimal("310"))
        self.assertEqual(len(conflicts), 1)  # SICAP total 310 ≠ export 305

    def test_missing_sicap_total_compares_the_product_with_the_export(self):
        # Review #3: with no SICAP total, 25 × 12.00 = 300 must still be compared with 305 in the export.
        cards, conflicts = self.build_new_da(sale_unit_price_ron=Decimal("12.00"), sale_total_ron=None)
        self.assertEqual(len(conflicts), 1)
        self.assertIn("fără total SICAP", conflicts[0])
        self.assertEqual(cards[0]["sale_unit_price"], "12.00")
        _, conflicts = self.build_new_da(sale_total_ron=None)  # 25 × 12.20 = 305 agrees
        self.assertEqual(conflicts, [])
        _, conflicts = self.build_new_da(export_changes={"currency_source": "EUR"}, sale_total_ron=None)
        self.assertEqual(len(conflicts), 1)  # RON prices cannot back an EUR total

    def test_changed_value_under_a_reviewed_excerpt_is_a_conflict(self):
        # Review #2: only the catalog price changes; arithmetic still holds, the reviewed excerpt does not.
        sicap = [self.sicap[0], sicap_row(self.gorj, catalog_unit_price_ron=Decimal("12.90"))]
        cards, report = self.build(sicap=sicap)
        self.assertEqual(cards[1]["catalog_unit_price"], "12.90")
        conflicts = report["DA40953191"]["conflicts"]
        self.assertEqual(len(conflicts), 1)
        self.assertIn("catalog_unit_price", conflicts[0])

    def test_flagged_duplicate_with_a_different_total_is_a_conflict(self):
        # Review #4: the duplicate flag must not hide a different amount.
        duplicate = export_row(self.gorj, record_id="dup", source_row_number=206088,
                               exact_duplicate_of=self.gorj["record_id"], amount_decimal=Decimal("310"))
        _, report = self.build(rows=self.rows + [duplicate])
        self.assertEqual([o["role"] for o in report["DA40953191"]["occurrences"]], ["different_total", "selected"])
        self.assertEqual(len(report["DA40953191"]["conflicts"]), 1)
        self.assertIn("marcat duplicat exact", report["DA40953191"]["conflicts"][0])

    def test_export_only_da_gets_a_total_only_card(self):
        cards, report = self.build(sicap=[self.sicap[0]])
        gorj = cards[1]
        self.assertEqual((gorj["amount_total"], gorj["quantity"], gorj["sale_unit_price"]), ("305", None, None))
        self.assertEqual([e["kind"] for e in gorj["evidence"]], ["seap_export"])
        self.assertFalse(report["DA40953191"]["sicap"])

    def test_two_eligible_rows_without_sicap_are_not_guessed(self):
        other = export_row(self.gorj, record_id="other", source_row_number=9)
        cards, report = self.build(rows=self.rows + [other], eligible=self.eligible | {"other"},
                                   sicap=[self.sicap[0]])
        self.assertEqual([c["procurement_reference"] for c in cards], ["DA40892403"])
        self.assertFalse(report["DA40953191"]["card"])
        self.assertTrue(report["DA40953191"]["conflicts"])

    def test_kept_cards_only_fill_missing_references(self):
        stale = deepcopy(self.gorj) | {"amount_total": "1"}
        cards, report = self.build(kept=[PARTIAL, stale])
        self.assertEqual([c["procurement_reference"] for c in cards], ["DA40737840", "DA40892403", "DA40953191"])
        self.assertEqual(cards[0], PARTIAL)
        self.assertEqual(cards[2]["amount_total"], "305")  # data wins over a kept copy
        self.assertEqual(report["DA40737840"]["origin"], "copied")

    def test_unknown_export_resource_is_an_error(self):
        with self.assertRaises(ValueError):
            build_corpus(self.rows, self.eligible, self.sicap, {}, PILOT)


class CommandLineTest(unittest.TestCase):
    def test_output_folder_must_differ_from_the_extract(self):
        # Review #1: --out == --data would overwrite the extract's manifest.json.
        with tempfile.TemporaryDirectory() as tmp:
            extract = Path(tmp) / "extras"
            extract.mkdir()
            original = b'{"release": "test"}\n'
            (extract / "manifest.json").write_bytes(original)
            for out in (extract, extract / ".." / "extras"):
                with self.subTest(out=str(out)), self.assertRaises(SystemExit) as stopped:
                    main(["--data", str(extract), "--out", str(out)])
                self.assertNotEqual(stopped.exception.code, 0)
            self.assertEqual((extract / "manifest.json").read_bytes(), original)
            self.assertEqual([p.name for p in extract.iterdir()], ["manifest.json"])


DATA = os.environ.get("SEAP_CORPUS_DATA")


@unittest.skipUnless(DATA, "SEAP_CORPUS_DATA nu este setat (extrasul privat seap-build-corpus v2).")
class PrivateExtractTest(unittest.TestCase):
    def test_private_extract_rebuilds_all_three_fixtures_from_data(self):
        inputs = load_inputs(Path(DATA))
        cards, report = build_corpus(inputs["all_rows"], inputs["eligible_ids"], inputs["sicap_rows"],
                                     inputs["export_urls"], PILOT)
        self.assertEqual(without_authority_id(cards), [PARTIAL, *PAIR])
        self.assertTrue(all(c.get("authority_id") for c in cards))
        self.assertEqual({r["origin"] for r in report.values()}, {"data"})
        self.assertEqual([o["role"] for o in report["DA40737840"]["occurrences"]], ["selected"])
        self.assertEqual([o["role"] for o in report["DA40953191"]["occurrences"]], ["exact_duplicate", "selected"])
        self.assertFalse(any(r["conflicts"] for r in report.values()))

    def test_cli_writes_corpus_and_manifest_that_answer_the_demo(self):
        with tempfile.TemporaryDirectory() as tmp:
            code = main(["--data", DATA, "--out", tmp])
            self.assertEqual(code, 0)
            cards = [json.loads(l) for l in (Path(tmp) / "corpus.jsonl").read_text(encoding="utf-8").splitlines()]
            manifest = json.loads((Path(tmp) / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual((manifest["cards"], manifest["cards_with_unit_price"], manifest["cards_total_only"]), (3, 2, 1))
        self.assertEqual(manifest["period"], {"from": "2026-07-02", "to": "2026-08-07"})
        question = "Care a avut prețul mai mic pe top între DA40892403 și DA40953191?"
        built, reviewed = answer_question(question, cards[1:]), answer_question(question, PAIR)
        self.assertEqual((built.status, built.explanation), (reviewed.status, reviewed.explanation))


if __name__ == "__main__":
    unittest.main()
