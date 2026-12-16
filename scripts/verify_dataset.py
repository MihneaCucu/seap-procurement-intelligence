"""Compare a full local rebuild with the private dataset-v1 release, without printing rows."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb
import pyarrow.parquet as pq
from dataset_exports import ROOT, digest
from export_refinement import TABLES


def compare_rows(db, expected: Path, actual: Path, rows: int) -> None:
    """Compare unordered rows including NULLs and repeated copies, with a bounded working set."""
    left, right = pq.ParquetFile(expected), pq.ParquetFile(actual)
    try:
        if left.schema_arrow != right.schema_arrow:
            raise ValueError(f"{expected.name}: schema changed")
        if left.metadata.num_rows != rows or right.metadata.num_rows != rows:
            raise ValueError(f"{expected.name}: row count differs from the release")
    finally:
        left.close()
        right.close()

    # Each row has a stable first column. Use its hash only for grouping. All values
    # are compared by EXCEPT ALL, so grouping collisions cannot hide differences.
    with TemporaryDirectory(prefix="seap-verify-") as directory:
        if rows > 500_000:
            parts = []
            for side, source in [("original", expected), ("rebuilt", actual)]:
                target = Path(directory) / side
                db.execute(
                    """COPY (SELECT *, hash(#1) % 64 AS comparison_bucket
                              FROM read_parquet($input, hive_partitioning=false))
                       TO $output (FORMAT PARQUET, PARTITION_BY (comparison_bucket), ROW_GROUP_SIZE 32768)""",
                    {"input": str(source), "output": str(target)},
                )
                parts.append({file.parent.name: file.parent for file in target.glob("*/*.parquet")})
            if parts[0].keys() != parts[1].keys():
                raise ValueError(f"{expected.name}: record groups differ")
            groups = [
                (parts[0][key] / "*.parquet", parts[1][key] / "*.parquet") for key in parts[0]
            ]
        else:
            groups = [(expected, actual)]

        # Equal total sizes plus multiset containment imply equality.
        for first, second in groups:
            difference = db.execute(
                """SELECT count(*) FROM (
                       SELECT * FROM read_parquet(?, hive_partitioning=false)
                       EXCEPT ALL
                       SELECT * FROM read_parquet(?, hive_partitioning=false)
                   )""",
                [str(first), str(second)],
            ).fetchone()[0]
            if difference:
                raise ValueError(f"{expected.name}: different rows or duplicate counts")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=ROOT / "data/processed/unified-v1")
    parser.add_argument("--release", type=Path, default=ROOT / "dataset")
    args = parser.parse_args()
    bnr_path = args.dataset / "bnr_report.json"
    if bnr_path.is_file():
        rate_policy = json.loads(bnr_path.read_text(encoding="utf-8")).get("rate_policy")
        if rate_policy == "latest-eligible":
            print(
                "The release used two BNR passes. For an exact rebuild, use --replay-dataset-v1 "
                "during enrichment in a separate build.",
                flush=True,
            )
    manifest = json.loads((args.release / "release-manifest.json").read_text(encoding="utf-8"))
    files = {item["name"]: item for item in manifest["files"]}
    names = {f"{table}.parquet" for table in TABLES}
    if (
        manifest["release"] != "dataset-v1"
        or set(files) != names
        or len(files) != len(manifest["files"])
    ):
        raise ValueError("Expected the four dataset-v1 tables")
    with duckdb.connect() as db:
        db.execute("SET threads=2")
        db.execute("SET memory_limit='3GB'")
        db.execute("SET preserve_insertion_order=false")
        for name in sorted(names):
            meta = files[name]
            expected = args.release / "files" / name
            actual = args.dataset / "refinement" / name
            if expected.stat().st_size != meta["bytes"] or digest(expected) != meta["sha256"]:
                raise ValueError(f"{name}: downloaded file does not match the release manifest")
            compare_rows(db, expected, actual, meta["rows"])
            print(f"{name}: {meta['rows']:,} rows agree", flush=True)


if __name__ == "__main__":
    main()
