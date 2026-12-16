"""Export local dataset tables and an optional aggregate Markdown report."""

from __future__ import annotations

import argparse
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
from dataset_reports import dataset_status, write_report

TABLES = (
    "source_resources",
    "organizations",
    "organization_name_variants",
    "cpv_categories",
    "procurement_records",
    "procurement_suppliers",
    "procurement_items",
    "bnr_exchange_rates",
    "currency_conversions",
    "record_quality",
)


def verify(c):
    checks = {
        "unique_record_ids": c.execute(
            "SELECT count(*)=count(DISTINCT record_id) FROM procurement_records"
        ).fetchone()[0],
        "unique_organization_ids": c.execute(
            "SELECT count(*)=count(DISTINCT organization_id) FROM organizations"
        ).fetchone()[0],
        "unique_conversion_records": c.execute(
            "SELECT count(*)=count(DISTINCT record_id) FROM currency_conversions"
        ).fetchone()[0],
        "valid_cpv_references": c.execute(
            "SELECT count(*)=0 FROM procurement_records r LEFT JOIN cpv_categories p ON p.cpv_code=r.cpv_code AND p.scheme_version=r.cpv_scheme_version WHERE r.cpv_code IS NOT NULL AND p.cpv_code IS NULL"
        ).fetchone()[0],
        "bnr_rate_references": c.execute("""SELECT count(*)=0 FROM currency_conversions v
    LEFT JOIN bnr_exchange_rates t ON t.rate_id=v.target_rate_id
    LEFT JOIN bnr_exchange_rates b ON b.rate_id=v.base_rate_id
    WHERE t.rate_id IS NULL OR t.currency<>v.target_currency
    OR (v.base_currency<>'RON' AND (b.rate_id IS NULL OR b.currency<>v.base_currency))""").fetchone()[
            0
        ],
        "bnr_rates_not_future": c.execute(
            """SELECT count(*)=0 FROM currency_conversions v JOIN bnr_exchange_rates t ON t.rate_id=v.target_rate_id LEFT JOIN bnr_exchange_rates b ON b.rate_id=v.base_rate_id WHERE t.rate_date>v.transaction_date OR b.rate_date>v.transaction_date"""
        ).fetchone()[0],
        "bnr_carry_at_most_7_days": c.execute(
            """SELECT count(*)=0 FROM currency_conversions v JOIN bnr_exchange_rates t ON t.rate_id=v.target_rate_id LEFT JOIN bnr_exchange_rates b ON b.rate_id=v.base_rate_id WHERE date_diff('day',t.rate_date,v.transaction_date)>7 OR date_diff('day',b.rate_date,v.transaction_date)>7"""
        ).fetchone()[0],
    }
    if not all(checks.values()):
        raise ValueError(checks)
    published_contacts = c.execute(
        "SELECT count(*) FILTER(WHERE regexp_matches(coalesce(title,''),'[[:alnum:]._%+-]+@[[:alnum:].-]+[.][[:alpha:]]{2,}')) FROM procurement_records"
    ).fetchone()[0]

    return {
        "checks": checks,
        "title_rows_with_email_pattern": published_contacts,
        "privacy_status": "Internal only. Pattern checks cannot establish anonymity.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dataset", type=dataset_directory, default=str(ROOT / "data/processed/unified-v1")
    )
    parser.add_argument(
        "--write-docs",
        action="store_true",
        help="Write reports/dataset-status.md inside the selected build",
    )
    args = parser.parse_args()
    out = args.dataset
    report = json.loads((out / "dataset_report.json").read_text(encoding="utf-8"))
    bnr = json.loads((out / "bnr_report.json").read_text(encoding="utf-8"))
    code_files = [
        "scripts/build_dataset.py",
        "scripts/download_bnr.py",
        "scripts/enrich_bnr.py",
        "scripts/export_dataset.py",
        "scripts/dataset_reports.py",
        "scripts/dataset_exports.py",
        "requirements.txt",
        "data/source_manifest.json",
    ]
    pipeline_manifest = {
        "duckdb_version": duckdb.__version__,
        "files": {name: digest(ROOT / name) for name in code_files},
        "bnr_manifest_sha256": digest(ROOT / "data/raw/bnr/manifest.json"),
    }
    if report["source_manifest_sha256"] != pipeline_manifest["files"]["data/source_manifest.json"]:
        raise ValueError("The source manifest changed since the build")
    with duckdb.connect(str(out / "procurement.duckdb"), read_only=True) as c:
        c.execute("SET memory_limit='3GB'")
        c.execute("SET threads=4")
        integrity = verify(c)
        if args.write_docs:
            markdown = dataset_status(report, bnr, integrity)
        manifest = export_tables(c, out, "tables", TABLES, "table")
        write_schema(c, out)
    write_json(out / "pipeline_manifest.json", pipeline_manifest)
    write_json(out / "integrity_report.json", integrity)
    write_json(out / "export_manifest.json", manifest)
    if args.write_docs:
        write_report(out, "dataset-status.md", markdown)
    print(
        json.dumps(
            {
                "checks": integrity["checks"],
                "exports": len(manifest),
                "bytes": sum(x["bytes"] for x in manifest),
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
