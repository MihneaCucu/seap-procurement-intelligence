"""Enrich a completed local dataset with official dated BNR conversions.

Daily historical analytical policy, not an intraday or accounting rule.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import date
from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation, localcontext
from pathlib import Path

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
from download_bnr import parse_archive

ROOT = Path(__file__).resolve().parents[1]


def prepare_rates(connection, replay: bool) -> None:
    """Pick a complete source/EUR quote pair for each distinct date and currency."""
    connection.execute("""
        CREATE TEMP TABLE days_to_convert AS
        SELECT DISTINCT transaction_date, currency_source
        FROM procurement_records_clean
        WHERE currency_source IS NOT NULL AND currency_source <> 'EUR'
    """)
    # Each pass uses the latest eligible quote, with no look-ahead and at most
    # seven calendar days of carry. The normal build uses the entire archive.
    connection.execute("""
        CREATE TEMP TABLE daily_quotes AS
        WITH intervals AS (
            SELECT currency, rate_id, rate_date,
                lead(rate_date) OVER (PARTITION BY currency ORDER BY rate_date) AS next_date
            FROM bnr_exchange_rates
        )
        SELECT currency, day::DATE AS transaction_date, rate_id
        FROM intervals, LATERAL generate_series(
            rate_date, least(coalesce(next_date - 1, rate_date + 7), rate_date + 7),
            INTERVAL 1 DAY
        ) AS d(day)
    """)
    connection.execute("""
        CREATE TEMP TABLE selected_rates AS
        SELECT d.*, b.rate_id AS base_rate_id, e.rate_id AS target_rate_id, false AS retained
        FROM days_to_convert d
        LEFT JOIN daily_quotes b ON b.currency = d.currency_source AND b.transaction_date = d.transaction_date
        LEFT JOIN daily_quotes e ON e.currency = 'EUR' AND e.transaction_date = d.transaction_date
    """)
    if replay:
        # The release first used archives through 2025, then filled ONLY gaps
        # after adding the next archive. Earlier transactions are identical.
        # Beyond the year boundary the only possible first-pass quote for
        # each currency is its last one in the original archives.
        connection.execute("""
            CREATE TEMP TABLE year_end_quotes AS
            SELECT currency, rate_id, rate_date
            FROM bnr_exchange_rates
            WHERE rate_date <= DATE '2025-12-31'
            QUALIFY row_number() OVER (PARTITION BY currency ORDER BY rate_date DESC) = 1
        """)
        connection.execute("""
            UPDATE selected_rates AS s
            SET base_rate_id = p.base_id, target_rate_id = p.eur_id, retained = true
            FROM (
                SELECT d.*, b.rate_id AS base_id, e.rate_id AS eur_id
                FROM days_to_convert d
                JOIN year_end_quotes e ON e.currency = 'EUR'
                    AND d.transaction_date <= e.rate_date + 7
                LEFT JOIN year_end_quotes b ON b.currency = d.currency_source
                    AND d.transaction_date <= b.rate_date + 7
                WHERE d.transaction_date > DATE '2025-12-31'
                  AND (d.currency_source = 'RON' OR b.rate_id IS NOT NULL)
            ) p
            WHERE s.transaction_date = p.transaction_date AND s.currency_source = p.currency_source
              AND (s.base_rate_id IS DISTINCT FROM p.base_id OR s.target_rate_id IS DISTINCT FROM p.eur_id)
        """)
    # Materialize before streaming Arrow batches on a separate cursor.
    connection.execute("""
        CREATE OR REPLACE TABLE conversion_candidates AS
        SELECT r.record_id, r.transaction_date, r.date_basis, r.currency_source AS base_currency,
               r.amount_decimal AS base_amount, p.retained,
               p.base_rate_id, b.rate_value AS base_rate, b.unit_multiplier AS base_multiplier,
               p.target_rate_id, e.rate_value AS target_rate, e.unit_multiplier AS target_multiplier
        FROM procurement_records_clean r
        JOIN selected_rates p USING (transaction_date, currency_source)
        LEFT JOIN bnr_exchange_rates b ON b.rate_id = p.base_rate_id
        LEFT JOIN bnr_exchange_rates e ON e.rate_id = p.target_rate_id
    """)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--dataset", type=Path, default=ROOT / "data/processed/unified-v1")
    p.add_argument(
        "--replay-dataset-v1",
        action="store_true",
        help=(
            "Reproduce the original two-pass archive import for release verification only. "
            "By default conversions use the latest eligible quote across all loaded archives."
        ),
    )
    a = p.parse_args()
    out = a.dataset
    meta = json.loads((ROOT / "data/raw/bnr/manifest.json").read_text())
    if meta["errors"] or not meta["archives"]:
        raise ValueError("BNR archive coverage incomplete")
    report = json.loads((out / "dataset_report.json").read_text())
    cutoff = date.fromisoformat(report["as_of"])
    years = sorted(arch["year"] for arch in meta["archives"])
    if years != list(range(years[0], years[-1] + 1)):
        raise ValueError("Expected distinct, consecutive BNR archives")
    if a.replay_dataset_v1 and not {2025, 2026}.issubset(years):
        raise ValueError("Release replay requires both the 2025 and 2026 BNR archives")
    quotes = []
    for arch in meta["archives"]:
        source = ROOT / arch["path"]
        if hashlib.sha256(source.read_bytes()).hexdigest() != arch["sha256"]:
            raise ValueError("BNR archive checksum changed")
        for r in parse_archive(source):
            quoted = date.fromisoformat(r["rate_date"])
            if quoted.year != arch["year"]:
                raise ValueError("BNR quote outside its archive year")
            if quoted <= cutoff:
                r["source_url"] = arch["url"]
                quotes.append(r)
    if not quotes:
        raise ValueError("No BNR quotes through the eligibility cutoff")
    db = out / "procurement.duckdb"
    if not db.is_file():
        raise FileNotFoundError(db)
    c = duckdb.connect(str(db))
    c.execute("SET threads=4")
    c.execute("SET memory_limit='3GB'")
    # Otherwise a missing January archive can look like a holiday and silently
    # reuse a prior-year rate, even after a more recent quote became available.
    needed = c.execute("""
        SELECT DISTINCT year(transaction_date) FROM procurement_records_clean
        WHERE currency_source IS NOT NULL AND currency_source <> 'EUR'
    """).fetchall()
    missing = sorted({year for (year,) in needed} - set(years))
    if missing:
        c.close()
        raise ValueError(f"Missing BNR archive years for eligible transactions: {missing}")
    t = pa.Table.from_pylist(quotes)
    c.register("quote_input", t)
    c.execute(
        "CREATE OR REPLACE TABLE bnr_exchange_rates AS SELECT rate_id,currency,rate_date::DATE rate_date,rate_value::DECIMAL(20,8) rate_value,unit_multiplier::INTEGER unit_multiplier,source_url FROM quote_input"
    )
    if c.execute("SELECT count(*)-count(DISTINCT rate_id) FROM bnr_exchange_rates").fetchone()[0]:
        raise ValueError("Duplicate BNR quote IDs")
    prepare_rates(c, a.replay_dataset_v1)
    schema = pa.schema(
        [
            ("conversion_id", pa.string()),
            ("record_id", pa.string()),
            ("transaction_date", pa.date32()),
            ("date_basis", pa.string()),
            ("base_currency", pa.string()),
            ("base_amount", pa.decimal128(28, 6)),
            ("target_currency", pa.string()),
            ("converted_amount", pa.decimal128(28, 6)),
            ("base_rate_id", pa.string()),
            ("target_rate_id", pa.string()),
            ("conversion_method", pa.string()),
        ]
    )
    path = out / "currency_conversions.parquet"
    tmp = path.with_suffix(".parquet.tmp")
    writer = pq.ParquetWriter(tmp, schema, compression="zstd")
    reader = (
        c.cursor()
        .execute(
            "SELECT * FROM conversion_candidates WHERE target_rate_id IS NOT NULL AND (base_currency='RON' OR base_rate_id IS NOT NULL)"
        )
        .to_arrow_reader(100000)
    )
    total = 0
    invalid = 0
    retained = 0
    try:
        with localcontext() as context:
            context.prec = 38
            for batch in reader:
                converted = []
                for r in batch.to_pylist():
                    try:
                        base = (
                            Decimal(1)
                            if r["base_currency"] == "RON"
                            else r["base_rate"] / Decimal(r["base_multiplier"])
                        )
                        target = r["target_rate"] / Decimal(r["target_multiplier"])
                        amount = (r["base_amount"] * base / target).quantize(
                            Decimal("0.000001"), rounding=ROUND_HALF_EVEN
                        )
                        if abs(amount) >= Decimal("1e22"):
                            raise InvalidOperation
                    except (InvalidOperation, ZeroDivisionError):
                        invalid += 1
                        continue
                    retained += int(r["retained"])
                    converted.append(
                        {
                            "conversion_id": "BNR:EUR:" + r["record_id"],
                            "record_id": r["record_id"],
                            "transaction_date": r["transaction_date"],
                            "date_basis": r["date_basis"],
                            "base_currency": r["base_currency"],
                            "base_amount": r["base_amount"],
                            "target_currency": "EUR",
                            "converted_amount": amount,
                            "base_rate_id": None
                            if r["base_currency"] == "RON"
                            else r["base_rate_id"],
                            "target_rate_id": r["target_rate_id"],
                            "conversion_method": "bnr_date_or_previous_max7_v1",
                        }
                    )
                if converted:
                    writer.write_table(pa.Table.from_pylist(converted, schema=schema))
                total += len(converted)
                print("BNR converted", f"{total:,}", flush=True)
    finally:
        writer.close()
    tmp.replace(path)
    c.execute(
        "CREATE OR REPLACE TABLE currency_conversions AS SELECT * FROM read_parquet(?)", [str(path)]
    )
    bad = c.execute(
        "SELECT count(*) FROM currency_conversions v JOIN bnr_exchange_rates e ON e.rate_id=v.target_rate_id WHERE e.rate_date>v.transaction_date OR e.currency<>v.target_currency"
    ).fetchone()[0]
    if bad:
        raise ValueError("Future or mismatched BNR quote")
    c.execute("""CREATE OR REPLACE VIEW procurement_analysis AS
 SELECT r.*,s.source_year,s.source_period,o.name authority_name,
 CASE WHEN r.currency_source='EUR' THEN r.amount_decimal ELSE v.converted_amount END amount_eur,
 v.target_rate_id,v.base_rate_id,v.conversion_method
 FROM procurement_records_clean r JOIN source_resources s USING(source_resource_id)
 LEFT JOIN organizations o ON o.organization_id=r.authority_id
 LEFT JOIN currency_conversions v USING(record_id)""")
    result = {
        "as_of": cutoff.isoformat(),
        "rate_policy": "dataset-v1-replay" if a.replay_dataset_v1 else "latest-eligible",
        "retained_earlier_quotes": retained,
        "last_quote_date": max(q["rate_date"] for q in quotes),
        "archives": len(meta["archives"]),
        "archive_start_year": min(x["year"] for x in meta["archives"]),
        "archive_end_year": max(x["year"] for x in meta["archives"]),
        "official_quotes": len(quotes),
        "converted_rows": c.execute("SELECT count(*) FROM currency_conversions").fetchone()[0],
        "invalid_conversion_arithmetic": invalid,
        "currency_already_eur": c.execute(
            "SELECT count(*) FROM procurement_records_clean WHERE currency_source='EUR'"
        ).fetchone()[0],
        "candidates_without_target_rate": c.execute(
            "SELECT count(*) FROM conversion_candidates WHERE target_rate_id IS NULL"
        ).fetchone()[0],
        "candidates_without_base_rate": c.execute(
            "SELECT count(*) FROM conversion_candidates WHERE base_currency<>'RON' AND base_rate_id IS NULL"
        ).fetchone()[0],
        "rates_later_than_transaction": bad,
        "maximum_carry_forward_days": 7,
        "method": "bnr_date_or_previous_max7_v1",
        "source": "https://curs.bnr.ro/files/xml/years/",
    }
    (out / "bnr_report.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    c.execute("DROP TABLE conversion_candidates")
    c.execute("CHECKPOINT")
    c.close()
    print(json.dumps(result, indent=2), flush=True)


if __name__ == "__main__":
    main()
