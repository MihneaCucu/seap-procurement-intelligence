"""Offline CLI regression tests with synthetic purchases, quotes and reference data."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from decimal import Decimal
from pathlib import Path

import duckdb
import openpyxl
import pyarrow as pa
import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parents[1]
OUT = Path("data/processed/trial build")


def write_json(path, value):
    path.write_text(json.dumps(value), encoding="utf-8")


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def source(root, path):
    return {
        "path": path.relative_to(root).as_posix(),
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
    }


def make_references(root):
    folder = root / "data/raw/reference"
    folder.mkdir(parents=True)
    onrc = folder / "test.csv"
    onrc.write_text(
        "CUI^DENUMIRE^FORMA_JURIDICA^COD_INMATRICULARE^DATA_INMATRICULARE\n"
        "42^TEST SRL^SRL^TEST^2020\n",
        encoding="utf-8",
    )
    xml = folder / "cpv-2008.xml"
    xml.write_text(
        '<CPV_CODE><CPV CODE="09100000-0"><TEXT LANG="RO">Combustibili</TEXT>'
        '<TEXT LANG="EN">Fuels</TEXT></CPV></CPV_CODE>',
        encoding="utf-8",
    )
    archive = folder / "cpv.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.write(xml, "cpv_2008.xml")
    book = openpyxl.Workbook()
    book.active.append(["old", "label"])
    book.active.append(["01000000-7", "Test"])
    crosswalk = folder / "cpv-correspondence.xlsx"
    book.save(crosswalk)
    book.close()
    write_json(
        folder / "validation_manifest.json",
        {
            "onrc": {**source(root, onrc), "snapshot_date": "2026-10-19"},
            "cpv2008": source(root, archive),
            "cpv2003_crosswalk": source(root, crosswalk),
            "cpv_xml_sha256": source(root, xml)["sha256"],
        },
    )
    folder = root / "data/raw/bnr"
    folder.mkdir()
    rates = folder / "quotes.xml"
    rates.write_text(
        '<DataSet xmlns="https://www.bnr.ro/xsd"><OrigCurrency>RON</OrigCurrency>'
        '<Cube date="2024-01-01"><Rate currency="EUR">5</Rate></Cube>'
        '<Cube date="2024-01-10"><Rate currency="EUR">6</Rate></Cube></DataSet>',
        encoding="utf-8",
    )
    write_json(
        folder / "manifest.json",
        {
            "archives": [
                {**source(root, rates), "year": 2024, "url": "https://example.invalid/rates"}
            ],
            "errors": [],
        },
    )


def make_imports(root):
    folder = root / "data/processed"
    # Two distinct references share a title, amount and date. There are no CPV labels.
    rows = [
        {
            "Autoritate contractanta": "TEST AUTHORITY",
            "CUI": "23",
            "Ofertant castigator": "TEST SRL",
            "CUI ofertant castigator": "42",
            "Tara ofertant": "RO",
            "Numar contract": ref,
            "Data contract": f"2024-01-{day:02d}",
            "Cod CPV": "09100000-0",
            "Denumire contract": "Contact example@example.invalid",
            "Valoare contract (RON)": "50",
            "source_sheet": "Test",
        }
        for ref, day in [("A", 8), ("B", 8), ("C", 9), ("D", 10)]
    ]
    pq.write_table(pa.Table.from_pylist(rows), folder / "test.parquet")
    resources = [
        {
            "resource_id": name,
            "package_id": "test",
            "year": 2024,
            "quarter": "t1",
            "path": "data/raw/test.csv",
            "url": "https://example.invalid/data",
        }
        for name in ("first", "second")
    ]
    write_json(
        root / "data/source_manifest.json",
        {
            "datasets": [{"package_id": "test", "license_title": "test"}],
            "resources": resources,
        },
    )
    write_json(
        folder / "import_report.json",
        {
            "tables": [
                {
                    "year": 2024,
                    "quarter": "t1",
                    "record_type": "contracts",
                    "source_resource_id": item["resource_id"],
                    "parquet_file": "data/processed/test.parquet",
                    "field_names": [key for key in rows[0] if key != "source_sheet"],
                    "rows": len(rows),
                }
                for item in resources
            ],
        },
    )


class DatasetExportTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / "project"
        self.root.mkdir()
        for folder in ("scripts", "schema"):
            shutil.copytree(
                ROOT / folder, self.root / folder, ignore=shutil.ignore_patterns("__pycache__")
            )
        shutil.copyfile(ROOT / "requirements.txt", self.root / "requirements.txt")
        (self.root / "data/processed").mkdir(parents=True)
        (self.root / "docs").mkdir()
        self.published = self.root / "docs/dataset-status.md"
        self.published.write_text("Published full collection", encoding="utf-8")
        make_imports(self.root)
        make_references(self.root)

    def cli(self, name, *args, success=True):
        result = subprocess.run(
            [sys.executable, "-B", f"scripts/{name}.py", *map(str, args)],
            cwd=self.root,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)
        return result

    def build(self):
        self.cli("build_dataset", "--output", OUT, "--as-of", "2024-01-09", "--limit-resources", 1)
        self.cli("enrich_bnr", "--dataset", OUT)

    def verify_files(self, out, base):
        core = load(out / "export_manifest.json")
        refined = load(out / "refinement/export_manifest.json")["exports"]
        self.assertEqual((len(core), len(refined)), (10, 4))
        for entry in core + refined:
            self.assertEqual(entry["path_base"], base)
            self.assertFalse(Path(entry["path"]).is_absolute())
            path = (self.root if base == "project" else out) / entry["path"]
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), entry["sha256"])
            self.assertEqual(pq.read_metadata(path).num_rows, entry["rows"])

    def test_partial_run_relative_paths_and_external_build(self):
        self.build()
        out = self.root / OUT
        self.cli("export_dataset", "--dataset", OUT, "--write-docs")
        self.cli("refine_dataset", "--dataset", OUT)
        self.cli("check_duplicate_examples", "--dataset", OUT)
        self.cli("report_refinement", "--dataset", OUT)
        self.cli("export_refinement", "--dataset", OUT)
        self.verify_files(out, "project")
        self.assertEqual(self.published.read_text(), "Published full collection")
        self.assertFalse((self.root / "docs/refinement-report.md").exists())
        for name in ["dataset-status.md", "refinement-report.md"]:
            text = (out / "reports" / name).read_text(encoding="utf-8")
            self.assertIn("Selecție parțială", text)
            self.assertIn("1/2", text)
            self.assertIn("Rânduri importate **4**", text)
            self.assertNotIn("example.invalid", text)
            self.assertNotIn(str(self.root), text)
        audit = load(out / "refinement_report.json")
        self.assertEqual(audit["duplicate_source_comparisons"]["pairs_compared"], 1)
        self.assertEqual(audit["screened_analytical_rows_withheld"], 3)
        self.assertIn(
            "în surse este **1**",
            (out / "reports/refinement-report.md").read_text(encoding="utf-8"),
        )
        # Seven calendar days qualify. On day eight, never borrow a later rate.
        with duckdb.connect(str(out / "procurement.duckdb"), read_only=True) as db:
            amounts = db.execute(
                "SELECT procurement_reference,amount_eur FROM procurement_analysis ORDER BY 1"
            ).fetchall()
            self.assertEqual(amounts, [("A", Decimal(10)), ("B", Decimal(10)), ("C", None)])
            self.assertEqual(db.execute("SELECT count(*) FROM bnr_exchange_rates").fetchone()[0], 1)
            exposed = db.execute(
                "SELECT count(title) FROM procurement_analysis_refined"
            ).fetchone()[0]
            self.assertEqual(exposed, 0)
        external = self.root.parent / "other build"
        out.rename(external)
        self.cli("export_dataset", "--dataset", external, "--write-docs")
        self.cli("export_refinement", "--dataset", external)
        self.verify_files(external, "dataset")

    def test_bad_limit_and_overwrite_are_rejected(self):
        out = self.root / OUT
        self.cli("build_dataset", "--output", OUT, "--limit-resources", 0, success=False)
        self.assertFalse(out.exists())
        self.cli("build_dataset", "--output", OUT)
        before = (out / "dataset_report.json").read_bytes()
        self.cli("build_dataset", "--output", OUT, success=False)
        self.assertEqual((out / "dataset_report.json").read_bytes(), before)

    def test_inconsistent_counts_fail_before_export(self):
        self.build()
        out = self.root / OUT
        report = load(out / "dataset_report.json")
        report["tables"]["procurement_records"] += 1
        write_json(out / "dataset_report.json", report)
        self.cli("export_dataset", "--dataset", OUT, "--write-docs", success=False)
        self.assertFalse((out / "tables").exists())
        self.assertFalse((out / "reports").exists())

    def test_release_verifier_counts_duplicate_rows_and_checks_the_manifest(self):
        release = self.root / "dataset"
        (release / "files").mkdir(parents=True)
        rebuilt = self.root / OUT / "refinement"
        rebuilt.mkdir(parents=True)
        files = []
        for name in [
            "duplicate_record_flags.parquet",
            "organization_resolution_map.parquet",
            "procurement_analysis_refined.parquet",
            "supplier_analysis_screened.parquet",
        ]:
            original = release / "files" / name
            pq.write_table(pa.table({"id": [1, 2, 1], "value": [None, "X", None]}), original)
            pq.write_table(pa.table({"id": [2, 1, 1], "value": ["X", None, None]}), rebuilt / name)
            files.append(
                {
                    "name": name,
                    "rows": 3,
                    "bytes": original.stat().st_size,
                    "sha256": hashlib.sha256(original.read_bytes()).hexdigest(),
                }
            )
        manifest = release / "release-manifest.json"
        write_json(manifest, {"release": "dataset-v1", "files": files})
        self.cli("verify_dataset", "--dataset", OUT)
        # Same distinct rows and total count, different multiplicities.
        pq.write_table(
            pa.table({"id": [2, 1, 2], "value": ["X", None, "X"]}), rebuilt / files[0]["name"]
        )
        changed = self.cli("verify_dataset", "--dataset", OUT, success=False)
        self.assertIn("duplicate counts", changed.stderr)
        files[0]["sha256"] = "0" * 64
        write_json(manifest, {"release": "dataset-v1", "files": files})
        invalid = self.cli("verify_dataset", "--dataset", OUT, success=False)
        self.assertIn("does not match the release manifest", invalid.stderr)

    def test_linked_inputs_preserve_logical_project_paths(self):
        processed = self.root / "data/processed"
        elsewhere = self.root.parent / "storage"
        processed.rename(elsewhere)
        try:
            processed.symlink_to(elsewhere, target_is_directory=True)
        except OSError as error:
            self.skipTest(f"Directory links unavailable: {error}")
        self.build()
        self.cli("export_dataset", "--dataset", self.root / OUT, "--write-docs")
        for entry in load(self.root / OUT / "export_manifest.json"):
            self.assertEqual(entry["path_base"], "project")
            self.assertTrue(entry["path"].startswith(OUT.as_posix() + "/"))
            self.assertTrue((self.root / entry["path"]).is_file())

    def test_missing_year_fails_instead_of_using_a_prior_december_quote(self):
        self.cli("build_dataset", "--output", OUT, "--limit-resources", 1)
        folder = self.root / "data/raw/bnr"
        rates = folder / "quotes.xml"
        rates.write_text(
            '<DataSet xmlns="https://www.bnr.ro/xsd"><OrigCurrency>RON</OrigCurrency>'
            '<Cube date="2023-12-31"><Rate currency="EUR">5</Rate></Cube></DataSet>',
            encoding="utf-8",
        )
        manifest = load(folder / "manifest.json")
        manifest["archives"][0].update(source(self.root, rates), year=2023)
        write_json(folder / "manifest.json", manifest)
        failure = self.cli("enrich_bnr", "--dataset", OUT, success=False)
        self.assertIn("Missing BNR archive years", failure.stderr)
        self.assertFalse((self.root / OUT / "currency_conversions.parquet").exists())

    def test_tampered_bnr_archive_is_rejected(self):
        self.cli("build_dataset", "--output", OUT, "--limit-resources", 1)
        (self.root / "data/raw/bnr/quotes.xml").write_text("changed", encoding="utf-8")
        failure = self.cli("enrich_bnr", "--dataset", OUT, success=False)
        self.assertIn("BNR archive checksum changed", failure.stderr)
        self.assertFalse((self.root / OUT / "bnr_report.json").exists())

    def test_release_replay_preserves_only_complete_first_pass_conversions(self):
        # A synthetic boundary different from the v1 source dates and exchange rates.
        parquet = self.root / "data/processed/test.parquet"
        rows = pq.read_table(parquet).to_pylist()
        cases = [(4, "RON"), (5, "RON"), (6, "RON"), (4, "HUF")]
        for row, (day, currency) in zip(rows, cases):
            row["Valoare"] = row.pop("Valoare contract (RON)")
            row["Moneda"] = currency
            row["Data contract"] = f"2026-01-{day:02d}"
        pq.write_table(pa.Table.from_pylist(rows), parquet)
        imported = self.root / "data/processed/import_report.json"
        report = load(imported)
        for table in report["tables"]:
            table["field_names"] = [field for field in rows[0] if field != "source_sheet"]
        write_json(imported, report)

        folder = self.root / "data/raw/bnr"
        rates = [
            ("2025-12-29", '<Rate currency="EUR">5</Rate>'),
            (
                "2026-01-02",
                '<Rate currency="EUR">4</Rate><Rate currency="HUF" multiplier="100">2</Rate>',
            ),
        ]
        archives = []
        for day, quotes in rates:
            path = folder / f"{day}.xml"
            path.write_text(
                '<DataSet xmlns="https://www.bnr.ro/xsd"><OrigCurrency>RON</OrigCurrency>'
                f'<Cube date="{day}">{quotes}</Cube></DataSet>',
                encoding="utf-8",
            )
            archives.append(
                {
                    **source(self.root, path),
                    "year": int(day[:4]),
                    "url": "https://example.invalid/rates",
                }
            )
        write_json(folder / "manifest.json", {"archives": archives, "errors": []})

        for mode, flags, expected, retained in [
            ("latest-eligible", [], ["12.5", "12.5", "12.5", "0.25"], 0),
            ("dataset-v1-replay", ["--replay-dataset-v1"], ["10", "10", "12.5", "0.25"], 2),
        ]:
            with self.subTest(mode=mode):
                out = OUT.parent / mode
                self.cli("build_dataset", "--output", out, "--limit-resources", 1)
                self.cli("enrich_bnr", "--dataset", out, *flags)
                self.cli("export_dataset", "--dataset", out, "--write-docs")
                summary = load(self.root / out / "bnr_report.json")
                self.assertEqual(summary["rate_policy"], mode)
                self.assertEqual(summary["retained_earlier_quotes"], retained)
                with duckdb.connect(
                    str(self.root / out / "procurement.duckdb"), read_only=True
                ) as db:
                    values = db.execute(
                        "SELECT amount_eur FROM procurement_analysis ORDER BY procurement_reference"
                    ).fetchall()
                self.assertEqual([x[0] for x in values], list(map(Decimal, expected)))
                text = (self.root / out / "reports/dataset-status.md").read_text(encoding="utf-8")
                self.assertEqual("în două etape" in text, bool(flags))
