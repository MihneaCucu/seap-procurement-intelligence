"""Export four internal dataset-v1 tables. Results remain private."""

from __future__ import annotations

import argparse
import datetime as dt
import json

import duckdb
from dataset_exports import (
    ROOT,
    dataset_directory,
    digest,
    export_tables,
    write_json,
    write_schema,
)

TABLES = (
    "procurement_analysis_refined",
    "supplier_analysis_screened",
    "organization_resolution_map",
    "duplicate_record_flags",
)


def check_projections(connection) -> None:
    # Check before exporting. A failed check must also stop python -O runs.
    fields = {r[0] for r in connection.execute("DESCRIBE procurement_analysis_refined").fetchall()}
    source_text = {
        "authority_name_source",
        "published_at_source",
        "contract_or_completion_date_source",
        "amount_source",
        "cpv_label_source",
    }
    if fields & source_text:
        raise ValueError("Unscreened source columns in the analytical projection")
    for view, source in (
        ("procurement_analysis_refined", "procurement_analysis"),
        ("supplier_analysis_screened", "procurement_suppliers"),
    ):
        result = connection.execute(
            f"SELECT (SELECT count(*) FROM {view}) = (SELECT count(*) FROM {source})"
        ).fetchone()
        if not result[0]:
            raise ValueError(f"{view} changed the row count")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dataset", default=str(ROOT / "data/processed/unified-v1"), type=dataset_directory
    )
    args = parser.parse_args()
    out = args.dataset
    directory = out / "refinement"
    report = json.loads((out / "refinement_report.json").read_text(encoding="utf-8"))
    bnr = json.loads((out / "bnr_report.json").read_text(encoding="utf-8"))
    if not report["checks"] or not all(report["checks"].values()):
        raise ValueError("Refinement checks must pass before export")
    files = [
        *sorted((ROOT / "scripts").glob("*.py")),
        *sorted((ROOT / "tests").glob("*.py")),
        ROOT / "requirements.txt",
        ROOT / "schema/data-model.sql",
        ROOT / "data/source_manifest.json",
    ]
    snapshot = {
        "note": "Files at export time. Earlier stages can predate these versions.",
        "files": {p.relative_to(ROOT).as_posix(): digest(p) for p in files},
        "validation_manifest_sha256": digest(ROOT / "data/raw/reference/validation_manifest.json"),
    }
    with duckdb.connect(str(out / "procurement.duckdb"), read_only=True) as connection:
        connection.execute("SET memory_limit='3GB'")
        connection.execute("SET threads=4")
        check_projections(connection)
        exports = export_tables(connection, out, "refinement", TABLES, "table_or_view")
        write_schema(connection, out)
    write_json(
        directory / "export_manifest.json",
        {
            "privacy_status": "Internal only. Screening is incomplete and the resolution map includes names.",
            "rate_policy": bnr["rate_policy"],
            "retained_earlier_quotes": bnr["retained_earlier_quotes"],
            "exports": exports,
        },
    )
    snapshot["exported_utc"] = dt.datetime.now(dt.timezone.utc).isoformat()
    write_json(directory / "code_snapshot.json", snapshot)


if __name__ == "__main__":
    main()
