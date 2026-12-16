# SEAP Procurement Intelligence

A Romania-focused data pipeline for collecting and preparing public procurement exports published through Romania's official open data portal, [data.gov.ro](https://data.gov.ro/).

## Team dataset

The project links the private [seap-data](https://github.com/MihneaCucu/seap-data) repository through the `dataset/` Git submodule. Dataset v1 contains screened analytical outputs for 2007–2025. Its release manifest pins the files, checksums and row counts used by the team.

After accepting the private repository invitation and signing in with `gh auth login`, run:

```bash
git submodule update --init dataset
python3 dataset/download.py
python3 -m pip install -r dataset/requirements.txt
python3 dataset/build_local_database.py
```

Open `dataset/files/procurement.duckdb` in read-only mode. Keep its Parquet files in the same directory. The [dataset README](https://github.com/MihneaCucu/seap-data#readme) explains access, schema and version updates.

## Data collected

- **Coverage:** 2007–2025 across the catalog periods available in this collection. Direct purchases and contracts are quarterly for 2019–2025; older years include contracts and, for selected years, subsequent contracts at annual, semester, or quarterly granularity.
- **Imported records:** **20,412,240** total: 16,224,190 direct purchases, 4,082,601 published contracts, and 105,449 subsequent contracts.
- **Sources** include 11 official catalog packages and 86 downloaded resources. The files comprise 45 CSV, 22 XLS and 19 XLSX. The catalog labels 12 of the XLS files as XLSX. [The data profile](docs/PROFIL_DATE_SEAP.md) retains the catalog labels.
- **Local storage:** 7.666 GB of raw sources and 1.590 GB of Parquet output. Large data files are excluded from Git.
- **Licenses:** vary by source package/year. 2021–2025 list CC BY 4.0; older packages list OGL-ROU-1.0. Check the manifest before reuse.

Coverage is not uniform across years. See the [Romanian data profile](docs/PROFIL_DATE_SEAP.md) for exact per-year counts, all 86 source files, licenses, parsing limitations, and additional Romanian government data sources under consideration.

## Download and import

Use Python 3.10+ and `curl` in a fresh environment. The v1 rebuild was tested with Python 3.13.3, DuckDB 1.5.6, pandas 2.2.3, PyArrow 23.0.1, openpyxl 3.1.5 and xlrd 2.0.2.

```bash
python3 -m pip install -r requirements.txt
python3 scripts/download_data.py
python3 scripts/import_data.py
```

A fresh import reads all 86 raw files. A repeat run can reuse existing Parquet files. The import report lists the license for each resource and dataset year. For an independent check, start in a clean data directory and retain the original downloads.

The 2018 Q1 published-contract CSV needs its leading and trailing spaces preserved. Trimming them changed 732 row fingerprints in a test import. If the importer detects a conflicting cached copy, it stops without overwriting it. Move only that file outside the processed directory, rerun the import and rebuild into a fresh output directory. [The data profile](docs/PROFIL_DATE_SEAP.md#contractele-publicate-în-t1-2018) explains the check.

## Local layout

- Raw exports: `data/raw/{year}/` and `data/raw/historical/`
- Parquet tables: `data/processed/{direct,contracts,contracts_subsequent}/year=YYYY/quarter=...parquet`
- Import counts and source schemas: `data/processed/import_report.json`
- Source IDs, URLs, sizes, and licenses: `data/source_manifest.json`

## A4 assistant (RAG demo)

`rag/` finds and compares A4 paper purchases, and every number in an answer cites its source. The demo runs on the test cards in `rag/tests/`, without the private dataset:

```bash
python -m pip install -r rag/requirements.txt
streamlit run rag/app.py
```

See [rag/APP.md](rag/APP.md) for the demo questions, [rag/EVALUATION.md](rag/EVALUATION.md) for the fixed evaluation set and its results (`python -m rag.evaluate`), and [rag/RETRIEVE.md](rag/RETRIEVE.md) for the search.

## Rebuild dataset-v1 locally

The [source manifest](data/source_manifest.json) covers the 2007–2025 exports. The separate 2026 procurement extension stays outside v1. Some transactions in 2025 exports were completed in January 2026, so the build also needs 2026 exchange rates.

**Choose the exchange-rate policy before building.** For a new analysis, omit `--replay-dataset-v1`. The default uses the latest eligible BNR quote on or before each transaction, with a seven-day limit. The commands below reproduce the historical team release.

The release used BNR archives through 2025 first and filled missing conversions after adding 2026. This retained the 31 December 2025 quote for 243 transactions completed on 5–7 January 2026. A full recalculation selects the 5 January quote for these rows. Only the euro amounts and target rate IDs changed in the comparison. Source amounts in lei are identical. Each run records the selected policy in `bnr_report.json`.

After [downloading and importing](#download-and-import), run the following from the repository root with the same Python environment. A full rebuild needs tens of GB of local disk space, including temporary files. Use a fresh output directory for every build. The analytical database, source files and individual records must stay private.

```bash
python3 scripts/download_bnr.py --start-year 2005 --end-year 2026
python3 scripts/download_validation_sources.py
OUT=data/processed/v1-rebuild
python3 scripts/build_dataset.py --output "$OUT" --as-of 2026-11-05
python3 scripts/enrich_bnr.py --dataset "$OUT" --replay-dataset-v1
python3 scripts/export_dataset.py --dataset "$OUT" --write-docs
python3 scripts/refine_dataset.py --dataset "$OUT"
python3 scripts/check_duplicate_examples.py --dataset "$OUT"
python3 scripts/report_refinement.py --dataset "$OUT"
python3 scripts/export_refinement.py --dataset "$OUT"
```

The reference download uses the 19 October 2026 [ONRC register](https://data.gov.ro/dataset/firme-19-10-2026) and [TED CPV vocabularies](https://ted.europa.eu/ro/simap/cpv). Install `unzip` if the local Python installation cannot decompress the TED archive. With verified local imports, BNR archives and reference files already in place, start at `OUT=...`. The scripts validate cached reference files against their local manifests. Keep those manifests with the build because upstream downloads can change.

For a short trial, add `--limit-resources 1` to the build command and use a different `OUT`. The subset can have different duplicate flags because the other sources are absent. Reports go to `$OUT/reports/` for both full and partial runs. Review the full-run aggregates before updating the tracked [quality report](docs/dataset-status.md) and [screening report](docs/refinement-report.md).

| Local output under `$OUT` | Purpose |
| --- | --- |
| `procurement.duckdb` and `tables/` | Original fields, normalized entities and audit tables for private analysis |
| `dataset_report.json` and `bnr_report.json` | Source hashes, date cutoff, row counts, exclusions and exchange-rate coverage |
| `refinement_report.json` and `refinement/duplicate_casebook.json` | ONRC, CPV and text checks plus a deterministic sample of possible duplicates |
| `refinement/export_manifest.json` and `refinement/code_snapshot.json` | Sizes, checksums and code versions at export time |
| `refinement/*.parquet` | Four team tables and intermediate audit tables. These can contain names and identifiers. Keep them private. |

Export manifests record paths relative to the project. With an output directory outside the repository, `path_base` is `dataset` and paths are relative to that build. The complete build retained 19,848,616 of 20,412,240 source rows for value analysis. Possible economic duplicates remain flagged for review.

### Check the build

Run the offline tests with synthetic data from the repository root.

```bash
python3 -m unittest discover -s tests -v
```

With access to the [private team release](#team-dataset), download its files once and compare a **full** rebuild.

```bash
python3 scripts/verify_dataset.py --dataset "$OUT"
```

The verifier checks the downloaded files against the pinned release manifest. It compares schemas and every row of all four tables, accounting for repeated rows and ignoring order. It needs temporary disk space and reports results without printing individual rows. Parquet checksums can differ across rebuilds because row order and compression can change. A build using the default rate policy is expected to differ from the historical release. The verifier flags those differences too.

These commands print any differences between a full historical rebuild and the checked-in aggregate reports.

```bash
diff -u docs/dataset-status.md "$OUT/reports/dataset-status.md"
diff -u docs/refinement-report.md "$OUT/reports/refinement-report.md"
```

## Additional Romanian sources

The profile documents official Romanian sources to assess next, including Ministry of Health public-hospital procurement exports, annual procurement plans (PAAP), ANAF institutional procurement disclosures, and CNSC decisions.

## Data model

The [relational model and diagram](docs/data-model.md) describe organizations, purchases, suppliers, CPV categories, items, source resources and BNR conversions. The [SQL schema](schema/data-model.sql) supports the small SQLite example. Each DuckDB build writes its physical table definitions to `physical-schema.sql`.

A reproducible relational example from the reviewed 32-row sample is available in [JSON](docs/data-sample-normalized.json):

```bash
python scripts/build_normalized_sample.py
```
