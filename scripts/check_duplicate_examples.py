"""Compare original-source fields for up to ten candidate pairs per priority.

This creates evidence for review, not automatically confirmed duplicates.
No names, titles, addresses or contact tokens are written to the casebook.
"""

from __future__ import annotations

import argparse
import json
import re
import unicodedata
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[1]
META = {
    "source_year",
    "source_quarter",
    "record_type",
    "source_resource_id",
    "source_file",
    "source_sheet",
    "file_row_number",
}


def key(x):
    return re.sub(
        "[^a-z0-9]", "", unicodedata.normalize("NFKD", x).encode("ascii", "ignore").decode().lower()
    )


def value(x):
    if x is None:
        return None
    s = re.sub(r"\s+", " ", str(x)).strip().upper()
    return None if s in ("", "NULL", "NAN", "N/A") else s


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--dataset", type=Path, default=ROOT / "data/processed/unified-v1")
    a = p.parse_args()
    out = a.dataset
    c = duckdb.connect(str(out / "procurement.duckdb"), read_only=True)
    c.execute("SET memory_limit='3GB'")
    imports = json.loads((ROOT / "data/processed/import_report.json").read_text())
    files = {t["source_resource_id"]: ROOT / t["parquet_file"] for t in imports["tables"]}
    selected = []
    sample_sizes = {}
    for priority in ("high_priority_review", "reference_match_review", "similar_purchase_review"):
        rows = (
            c.execute(
                "SELECT * FROM approximate_duplicate_candidates WHERE review_priority=? ORDER BY sha256(record_id_a||record_id_b) LIMIT 10",
                [priority],
            )
            .fetchdf()
            .to_dict("records")
        )
        selected.extend(rows)
        sample_sizes[priority] = len(rows)
    cache = {}
    results = []
    for pair in selected:
        original = []
        facts = []
        for field in ("record_id_a", "record_id_b"):
            rid = pair[field]
            row = c.execute(
                "SELECT source_resource_id,parsed_file_row_number,procurement_reference,published_at,transaction_date FROM procurement_records WHERE record_id=?",
                [rid],
            ).fetchone()
            if rid not in cache:
                data = c.execute(
                    "SELECT * FROM read_parquet(?,file_row_number=true,hive_partitioning=false) WHERE file_row_number=?",
                    [str(files[row[0]]), row[1]],
                )
                raw = dict(zip([d[0] for d in data.description], data.fetchone()))
                cache[rid] = {key(k): value(v) for k, v in raw.items() if k not in META}
            original.append(cache[rid])
            facts.append(row)
        common = original[0].keys() & original[1].keys()
        differences = sorted(k for k in common if original[0][k] != original[1][k])
        if not pair["same_reference"]:
            recommendation = "retain_distinct_references"
        elif facts[0][3] != facts[1][3]:
            recommendation = "publication_variation_requires_notice_review"
        else:
            recommendation = "retain_pending_notice_review"
        results.append(
            {
                "record_id_a": pair["record_id_a"],
                "record_id_b": pair["record_id_b"],
                "priority": pair["review_priority"],
                "same_reference": bool(pair["same_reference"]),
                "same_notice": bool(pair["same_notice"]),
                "same_transaction_date": facts[0][4] == facts[1][4],
                "same_publication_date": facts[0][3] == facts[1][3],
                "same_source_resource": facts[0][0] == facts[1][0],
                "different_shared_source_fields": differences,
                "source_schema_fields_only_a": sorted(original[0].keys() - original[1].keys()),
                "source_schema_fields_only_b": sorted(original[1].keys() - original[0].keys()),
                "recommendation": recommendation,
                "human_review_status": "pending",
                "automatic_deletion": False,
            }
        )
    output = {
        "scope": f"{len(results)} deterministic examples for review. The sample is not statistically representative.",
        "method": "Full shared source-column comparison after whitespace/case and missing-marker normalization; no personal values exported.",
        "cases": results,
    }
    (out / "refinement/duplicate_casebook.json").write_text(
        json.dumps(output, indent=2), encoding="utf-8"
    )
    summary = {
        label: sum(r["recommendation"] == label for r in results)
        for label in sorted({r["recommendation"] for r in results})
    }
    report = json.loads((out / "refinement_report.json").read_text())
    report["duplicate_source_comparisons"] = {
        "pairs_compared": len(results),
        "sample_by_priority": sample_sizes,
        "recommendations": summary,
        "confirmed_duplicates": 0,
        "human_review_status": "pending",
    }
    (out / "refinement_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print(
        json.dumps(
            {"pairs_compared": len(results), "recommendations": summary, "automatic_deletions": 0},
            indent=2,
        )
    )
    c.close()


if __name__ == "__main__":
    main()
