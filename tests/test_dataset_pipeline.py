"""Regression checks for source formats encountered in the full SEAP import."""

import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


pipeline = load("dataset_pipeline", "scripts/build_dataset.py")
bnr = load("bnr_download", "scripts/download_bnr.py")


class DatasetRegressionTests(unittest.TestCase):
    def test_unpadded_source_date_and_unknown_locale(self):
        with duckdb.connect() as c:
            expr = pipeline.date_expr("value", {"value": "mdy"})
            actual = c.execute(
                f"SELECT {expr} FROM (SELECT '7/5/2023 8:24:15 AM' AS value)"
            ).fetchone()[0]
            self.assertEqual(actual.isoformat(), "2023-07-05")
            expr = pipeline.date_expr("value", {"value": "unknown"})
            self.assertIsNone(
                c.execute(f"SELECT {expr} FROM (SELECT '7/5/2023' AS value)").fetchone()[0]
            )

    def test_grouped_amounts_exact_duplicates_and_missing_values(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "data/processed").mkdir(parents=True)
            rows = []
            for ref, amount in [("A", "1,234,567"), ("B", "3,720"), ("B", "3,720"), ("C", "bad")]:
                rows.append(
                    {
                        "Autoritate contractanta": "TEST AUTHORITY",
                        "CUI": "123456",
                        "Numar contract": ref,
                        "Data contract": "2023-07-05",
                        "Cod CPV": "09100000-0",
                        "Valoare contract (RON)": amount,
                        "source_sheet": "Sheet1",
                    }
                )
            path = root / "data/processed/input.parquet"
            pq.write_table(pa.Table.from_pylist(rows), path)
            fields = [k for k in rows[0] if k != "source_sheet"]
            report = {
                "tables": [
                    {
                        "year": "2023",
                        "quarter": "t1",
                        "record_type": "contracts",
                        "source_resource_id": "test-resource",
                        "parquet_file": "data/processed/input.parquet",
                        "field_names": fields,
                        "rows": 4,
                    }
                ]
            }
            manifest = {
                "datasets": [{"package_id": "test-package", "license_title": "test"}],
                "resources": [
                    {
                        "resource_id": "test-resource",
                        "package_id": "test-package",
                        "path": "data/raw/input.csv",
                        "url": "https://example.invalid/input.csv",
                        "year": "2023",
                        "quarter": "t1",
                    }
                ],
            }
            (root / "data/processed/import_report.json").write_text(json.dumps(report))
            (root / "data/source_manifest.json").write_text(json.dumps(manifest))
            previous = pipeline.ROOT
            pipeline.ROOT = root
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    pipeline.build(root / "output")
            finally:
                pipeline.ROOT = previous
            with duckdb.connect(str(root / "output/procurement.duckdb"), read_only=True) as c:
                value = c.execute(
                    "SELECT amount_decimal FROM procurement_records WHERE procurement_reference='A'"
                ).fetchone()[0]
                self.assertEqual(str(value), "1234567.000000")
                self.assertEqual(
                    c.execute("SELECT count(*) FROM procurement_records").fetchone()[0], 4
                )
                self.assertEqual(
                    c.execute("SELECT count(*) FROM procurement_records_clean").fetchone()[0], 2
                )
                self.assertEqual(
                    c.execute(
                        "SELECT count(*) FROM procurement_records WHERE exact_duplicate_of IS NOT NULL"
                    ).fetchone()[0],
                    1,
                )
                self.assertEqual(
                    c.execute(
                        "SELECT count(*) FROM procurement_records WHERE currency_source='RON'"
                    ).fetchone()[0],
                    4,
                )

    def test_bnr_absent_quotes_and_multiplier(self):
        xml = """<DataSet xmlns="http://www.bnr.ro/xsd"><Header><OrigCurrency>RON</OrigCurrency></Header><Body><Cube date="2025-01-03"><Rate currency="EUR">4.9749</Rate><Rate currency="HUF" multiplier="100">1.2040</Rate><Rate currency="BGN">-</Rate></Cube></Body></DataSet>"""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "rates.xml"
            path.write_text(xml)
            rates = bnr.parse_archive(path)
            self.assertEqual(len(rates), 2)
            self.assertEqual(rates[1]["unit_multiplier"], 100)
            self.assertEqual(rates[0]["rate_date"], "2025-01-03")
            path.write_text(xml.replace("http://www.bnr.ro/xsd", "https://www.bnr.ro/xsd"))
            self.assertEqual(bnr.parse_archive(path), rates)


if __name__ == "__main__":
    unittest.main()
