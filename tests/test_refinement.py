"""Regression checks for privacy signals and official-reference parsing."""

import importlib.util
import tempfile
import unittest
from pathlib import Path

import duckdb
import openpyxl

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("refinement", ROOT / "scripts/refine_dataset.py")
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


class RefinementTests(unittest.TestCase):
    def test_contact_signals_without_treating_cpv_as_a_phone(self):
        with duckdb.connect() as c:
            for text, pattern in [
                ("Contact test@example.invalid", m.EMAIL),
                ("Telefon +40 7" + "0" * 8, m.PHONE),
                ("Tel. 07" + "0" * 8, m.PHONE),
                ("Cont RO00 TEST " + "0" * 16, m.IBAN),
                ("Cod 1" + "0" * 12, m.PERSON_ID),
                ("Livrare Str. TEST", m.CONTEXT),
            ]:
                self.assertTrue(
                    c.execute("SELECT regexp_matches(?,?)", [text, pattern]).fetchone()[0]
                )
            self.assertFalse(
                c.execute("SELECT regexp_matches(?,?)", ["09100000-0", m.PHONE]).fetchone()[0]
            )

    def test_legal_name_formatting_does_not_require_fuzzy_identity_merge(self):
        with duckdb.connect() as c:
            expression = m.name_expr("value")
            values = c.execute(
                f"SELECT {expression} FROM (VALUES ('S.C. FIRMA TEST S.R.L.'),('Firma Test SRL')) t(value)"
            ).fetchall()
            self.assertEqual(values[0], values[1])

    def test_historical_version_context_does_not_force_current_labels(self):
        with duckdb.connect() as c:
            expr = m.reference_scheme_sql()
            sql = f"""SELECT {expr} FROM (VALUES
                ('2007-01-01'::DATE,'09100000-0','09100000-0',NULL),
                ('2020-01-01'::DATE,'09100000-0',NULL,NULL),
                ('2020-01-01'::DATE,NULL,'01000000-7',NULL),
                (NULL::DATE,NULL,NULL,NULL)) v(reference_date,current_code,legacy_code,recovered_code)"""
            self.assertEqual(c.execute(sql).fetchall(), [("2003",), ("2008",), (None,), (None,)])

    def test_reference_parser_preserves_versions(self):
        with tempfile.TemporaryDirectory() as directory:
            d = Path(directory)
            (d / "cpv-2008.xml").write_text(
                '<CPV_CODE><CPV CODE="09100000-0"><TEXT LANG="RO">Combustibili</TEXT><TEXT LANG="EN">Fuels</TEXT></CPV></CPV_CODE>'
            )
            book = openpyxl.Workbook()
            a = book.active
            a.append(["old", "label", "new", "label"])
            a.append(["01000000-7", "Legacy label", "09100000-0", "Fuels"])
            b = book.create_sheet()
            b.append(["new", "label", "old", "label"])
            b.append(["09100000-0", "Fuels", "01000000-7", "Legacy label"])
            book.save(d / "cpv-correspondence.xlsx")
            book.close()
            rows = m.official_cpv(d)
            self.assertEqual(len(rows), 2)
            self.assertEqual({r["scheme_version"] for r in rows}, {"2003", "2008"})
            self.assertEqual(rows[0]["label_ro"], "Combustibili")
            self.assertEqual(
                m.label_key("Hârtie pentru fotocopiatoare (Rev.2)"),
                m.label_key("Hartie pentru fotocopiatoare"),
            )


if __name__ == "__main__":
    unittest.main()
