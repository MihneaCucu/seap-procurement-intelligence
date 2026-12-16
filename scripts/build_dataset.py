"""Build the full LOCAL analytical dataset; personal supplier data is not for publication.

Writes into a new output folder and never replaces original Parquet imports.
A successful canonicalization is recorded in dataset_report.json; BNR enrichment
and export are separate steps. Rebuilds are explicit.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import re
import time
import unicodedata
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[1]
V1_CUTOFF = dt.date(2026, 11, 5)
ALIASES = {
    "authority_name": [
        "Autoritate contractanta",
        "AUTORITATE_CONTRACTANTA",
        "AutoritateContractanta",
        "DENUMIRE_AC",
        "NUME_AC",
    ],
    "authority_identifier": [
        "CUI autoritate contractanta",
        "CUI autoritate conractanta",
        "CUI autoritate",
        "AUTORITATE_CONTRACTANTA_CUI",
        "AutoritateContractantaCUI",
        "CUI_AC",
        "CUI",
    ],
    "supplier_name": ["Ofertant castigator", "Ofertant", "CASTIGATOR", "Castigator", "Catigator"],
    "supplier_identifier": [
        "CUI ofertant castigator",
        "CUI_OFERTANT",
        "CASTIGATOR_CUI",
        "CastigatorCUI",
        "CUI castigator",
        "CUI_CASTIGATOR",
        "CUI_OF",
    ],
    "supplier_country": [
        "Tara ofertant castigator",
        "Tara ofertant",
        "TARA_CASTIGATOR",
        "CASTIGATOR_TARA",
        "CastigatorTara",
        "Tara castigator",
        "Tara",
    ],
    "reference": [
        "Numar achizitie directa",
        "Numar achizitie",
        "Numar achizite",
        "NUMAR_ACHIZITIE_DIRECTA",
        "NUMAR_ACHIZITIE",
        "Numar contract",
        "NumarContract",
        "NUMAR_ANUNT",
    ],
    "title": [
        "Denumire achizitie",
        "DENUMIRE_ACHIZITIE",
        "DENUMIRE",
        "Denumire",
        "TitluContract",
        "TITLU_CONTRACT",
        "Denumire contract",
        "DENUMIRE_CONTRACT",
    ],
    "cpv": ["Cod CPV", "CPV_CODE", "CPVCode", "Codcpv"],
    "cpv_label": ["Denumire CPV", "DENUMIRE_CPV", "NUME_CPV"],
    "amount": [
        "Valoare achizitie (RON)",
        "VALOARE_ATRIBUITA_RON",
        "Valoare atribuita (RON)",
        "VALOARE_ACHIZITIE",
        "Valoare contract (RON)",
        "VALOARE_CONTRACT_RON",
        "Valoare",
        "VALOARE",
    ],
    "currency": ["Moneda", "MONEDA"],
    "contract_type": ["Tip contract", "TipContract", "TIP_CONTRACT"],
    "procedure_type": ["Tip procedura", "TipProcedura", "TIP_PROCEDURA"],
    "number_of_offers": ["NumarOfertePrimite", "NUMAR_OFERTE", "Numar oferte"],
    "contract_date": ["Data contract", "DataContract", "DATA_CONTRACT"],
    "completion_date": ["Data finalizare", "DATA_FINALIZARE"],
    "award_date": ["DATA_ATRIBUIRE_ACHIZITIE", "Data atribuire"],
    "published_date": [
        "Data publicare.1",
        "Data publicare anunt atribuire",
        "Data anunt atribuire",
        "DataAnuntAtribuire",
        "DATA_ANUNT_ATRIBUIRE",
        "DATA_PUBLICARE_ACHIZITIE",
        "DATA_PUBLICARE",
        "Data publicare",
        "DATA_ANUNT",
    ],
    "notice": ["Numar anunt atribuire", "NumarAnuntAtribuire", "NUMAR_ANUNT_ATRIBUIRE"],
    "lot": ["Numar lot", "NUMAR_LOT"],
}


def norm(x):
    return re.sub(
        "[^a-z0-9]", "", unicodedata.normalize("NFKD", x).encode("ascii", "ignore").decode().lower()
    )


def ident(x):
    return '"' + x.replace('"', '""') + '"'


def lit(x):
    return "'" + str(x).replace("'", "''") + "'"


def digest(p):
    h = hashlib.sha256()
    with p.open("rb") as f:
        for block in iter(lambda: f.read(4 * 1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def mapping(fields):
    names = {norm(x): x for x in fields}
    return {
        k: next((names[norm(a)] for a in vals if norm(a) in names), None)
        for k, vals in ALIASES.items()
    }


def cleaned(col):
    if col is None:
        return "NULL::VARCHAR"
    expr = f"trim(regexp_replace(CAST({ident(col)} AS VARCHAR), '[\\r\\n\\t ]+', ' ', 'g'))"
    return f"CASE WHEN upper({expr}) IN ('','NULL','N/A','NAN','NONE') THEN NULL ELSE {expr} END"


def date_expr(field, slash_policy):
    # Slash dates are interpreted only when a file's unambiguous dates identify locale.
    policy = slash_policy.get(field, "unknown")
    slash = {"mdy": "%m/%d/%Y", "dmy": "%d/%m/%Y"}.get(policy)
    formats = ["%Y-%m-%d", "%d.%m.%Y", "%d-%m-%Y"] + ([slash] if slash else [])
    return (
        "coalesce("
        + ",".join(
            f"try_strptime(substr(split_part({ident(field)},' ',1),1,10),{lit(fmt)})::DATE"
            for fmt in formats
        )
        + ")"
    )


def build(out: Path, limit: int | None = None, as_of: dt.date = V1_CUTOFF):
    if limit is not None and limit < 1:
        raise ValueError("--limit-resources must be positive")
    if as_of < dt.date(2005, 7, 1):
        raise ValueError("--as-of predates the supported BNR period")
    report = json.loads((ROOT / "data/processed/import_report.json").read_text())
    manifest = json.loads((ROOT / "data/source_manifest.json").read_text())
    tables = report["tables"][:limit]
    selected_ids = [t["source_resource_id"] for t in tables]
    expected_ids = {r["resource_id"] for r in manifest["resources"]}
    if not tables or len(set(selected_ids)) != len(tables) or not set(selected_ids) <= expected_ids:
        raise ValueError("Expected distinct, known resources in the import report")
    if len(expected_ids) != len(manifest["resources"]):
        raise ValueError("Duplicate resource IDs in the source manifest")
    started = time.time()
    out.mkdir(parents=True, exist_ok=False)
    db = out / "procurement.duckdb"
    c = duckdb.connect(str(db))
    c.execute("SET threads=4")
    c.execute("SET memory_limit='3GB'")
    c.execute(f"SET temp_directory={lit(out / 'tmp')}")
    packages = {p["package_id"]: p for p in manifest["datasets"]}
    resources = {r["resource_id"]: r for r in manifest["resources"]}
    audits = []
    for index, t in enumerate(tables, 1):
        p = ROOT / t["parquet_file"]
        fields = t["field_names"]
        m = mapping(fields)
        for key in ("authority_name", "reference", "amount"):
            if not m[key]:
                raise ValueError(f"Unmapped required field {key} in {p}")
        select = [f"{cleaned(col)} AS {ident(key)}" for key, col in m.items()]
        if m["amount"] and ("ron" in norm(m["amount"]) or norm(m["amount"]) == "valoareachizitie"):
            select = [x for x in select if not x.endswith(' AS "currency"')] + [
                "'RON'::VARCHAR AS currency"
            ]
            currency_origin = "RON is explicit in amount column or documented export schema"
        else:
            currency_origin = m["currency"]
        # Fingerprint all source columns, not just selected fields: conservative exact-row duplicate detection.
        raw_pairs = ",".join(f"{ident(col)} := {ident(col)}" for col in fields)
        source_id = t["source_resource_id"]
        sql = f"""CREATE OR REPLACE TEMP TABLE incoming AS SELECT
    sha256({lit(source_id)} || ':' || CAST(file_row_number AS VARCHAR)) AS record_id,
    {lit(source_id)} AS source_resource_id, source_sheet,
    row_number() OVER(PARTITION BY source_sheet ORDER BY file_row_number) AS source_row_number,
    file_row_number AS parsed_file_row_number,
    {int(t["year"])}::INTEGER AS source_year, {lit(t["quarter"])} AS source_period,
    {lit({"direct": "direct_purchase", "contracts": "published_contract", "contracts_subsequent": "subsequent_contract"}[t["record_type"]])} AS record_type,
    sha256(to_json(struct_pack({raw_pairs}))) AS source_fingerprint,
    {",".join(select)}
    FROM read_parquet({lit(p)},file_row_number=true,hive_partitioning=false)"""
        c.execute(sql)
        locale = {}
        for key in ("contract_date", "completion_date", "award_date", "published_date"):
            dmy, mdy = c.execute(
                f"SELECT count(*) FILTER(WHERE try_cast(split_part({ident(key)},'/',1) AS INTEGER)>12),count(*) FILTER(WHERE try_cast(split_part({ident(key)},'/',2) AS INTEGER)>12) FROM incoming WHERE regexp_full_match({ident(key)}, '[0-9]{{1,2}}/[0-9]{{1,2}}/[0-9]{{4}}.*')"
            ).fetchone()
            locale[key] = "dmy" if dmy and not mdy else "mdy" if mdy and not dmy else "unknown"
        date_cols = ",".join(
            f"{date_expr(k, locale)} AS {k}_parsed"
            for k in ("contract_date", "completion_date", "award_date", "published_date")
        )
        grouped, decimal_comma, european = c.execute(
            "SELECT count(*) FILTER(WHERE regexp_full_match(amount,'[+-]?[0-9]{1,3}(,[0-9]{3}){2,}([.][0-9]+)?')),count(*) FILTER(WHERE regexp_full_match(amount,'[+-]?[0-9]+,[0-9]{1,2}')),count(*) FILTER(WHERE regexp_full_match(amount,'[+-]?[0-9]{1,3}([.][0-9]{3})+,[0-9]{1,2}')) FROM incoming"
        ).fetchone()
        amount_format = (
            "comma_thousands"
            if grouped and not decimal_comma and not european
            else "decimal_comma"
            if decimal_comma and not grouped
            else "dot_decimal"
        )
        if amount_format == "comma_thousands":
            amount_sql = "CASE WHEN regexp_full_match(amount,'[+-]?[0-9]{1,3}(,[0-9]{3})+([.][0-9]+)?') THEN try_cast(replace(amount,',','') AS DECIMAL(28,6)) WHEN regexp_full_match(amount,'[+-]?[0-9]+([.][0-9]+)?([eE][+-]?[0-9]+)?') THEN try_cast(amount AS DECIMAL(28,6)) END"
        elif amount_format == "decimal_comma":
            amount_sql = "CASE WHEN regexp_full_match(amount,'[+-]?[0-9]+,[0-9]+') THEN try_cast(replace(amount,',','.') AS DECIMAL(28,6)) WHEN regexp_full_match(amount,'[+-]?[0-9]{1,3}([.][0-9]{3})+,[0-9]+') THEN try_cast(replace(replace(amount,'.',''),',','.') AS DECIMAL(28,6)) WHEN regexp_full_match(amount,'[+-]?[0-9]+([.][0-9]+)?([eE][+-]?[0-9]+)?') THEN try_cast(amount AS DECIMAL(28,6)) END"
        else:
            amount_sql = "CASE WHEN regexp_full_match(amount,'[+-]?[0-9]+([.][0-9]+)?([eE][+-]?[0-9]+)?') THEN try_cast(amount AS DECIMAL(28,6)) END"
        c.execute(f"""CREATE OR REPLACE TEMP TABLE normalized AS SELECT *,
   {date_cols},
   {amount_sql} AS amount_parsed,
   CASE WHEN regexp_full_match(cpv,'[0-9]{{8}}-[0-9]') THEN cpv END AS cpv_valid,
   CASE WHEN NOT regexp_full_match(cpv,'[0-9]{{8}}-[0-9]') AND cpv_label IS NULL THEN cpv ELSE cpv_label END AS cpv_label_actual,
   upper(currency) AS currency_normalized,
   CASE WHEN regexp_full_match(upper(replace(authority_identifier,' ','')), '(RO)?[0-9]{{2,10}}')
    THEN ltrim(regexp_replace(upper(replace(authority_identifier,' ','')),'^RO',''),'0') END AS authority_id_normalized,
   CASE WHEN regexp_full_match(upper(replace(supplier_identifier,' ','')), '(RO)?[0-9]{{2,10}}')
    THEN ltrim(regexp_replace(upper(replace(supplier_identifier,' ','')),'^RO',''),'0') END AS supplier_id_normalized,
   CASE WHEN upper(supplier_country) IN ('ROMANIA','ROMÂNIA','RO','ROU') OR upper(supplier_identifier) LIKE 'RO%' THEN 'RO'
    WHEN supplier_country IS NOT NULL THEN upper(supplier_country) ELSE 'UNKNOWN' END AS supplier_country_normalized
   FROM incoming""")
        c.execute("""CREATE OR REPLACE TEMP TABLE ready AS SELECT *,
   CASE WHEN authority_name IS NOT NULL THEN sha256('org:'||CASE WHEN nullif(authority_id_normalized,'') IS NOT NULL THEN 'RO:'||authority_id_normalized ELSE 'source:'||record_id||':authority' END) END AS authority_id,
   CASE WHEN supplier_name IS NOT NULL THEN sha256('org:'||CASE WHEN nullif(supplier_id_normalized,'') IS NOT NULL AND supplier_country_normalized='RO' THEN 'RO:'||supplier_id_normalized WHEN supplier_identifier IS NOT NULL THEN 'provisional:'||supplier_country_normalized||':'||supplier_identifier||':'||upper(supplier_name) ELSE 'source:'||record_id||':supplier' END) END AS supplier_id,
   CASE WHEN record_type='direct_purchase' THEN coalesce(award_date_parsed,completion_date_parsed,contract_date_parsed) ELSE contract_date_parsed END AS transaction_date,
   CASE WHEN record_type<>'direct_purchase' AND contract_date_parsed IS NOT NULL THEN 'contract_date'
    WHEN award_date_parsed IS NOT NULL THEN 'award_date' WHEN completion_date_parsed IS NOT NULL THEN 'completion_date'
    WHEN record_type='direct_purchase' AND contract_date_parsed IS NOT NULL THEN 'contract_date' END AS date_basis
   FROM normalized""")
        if index == 1:
            c.execute("CREATE TABLE staging AS SELECT * FROM ready")
        else:
            c.execute("INSERT INTO staging BY NAME SELECT * FROM ready")
        audit = {
            "resource_id": source_id,
            "year": t["year"],
            "period": t["quarter"],
            "kind": t["record_type"],
            "input_rows": t["rows"],
            "parquet_sha256": digest(p),
            "field_mapping": m,
            "currency_rule": currency_origin,
            "amount_format": amount_format,
            "slash_date_locale": locale,
            "quality": c.execute(
                'SELECT count(*) AS "rows",count(*) FILTER(WHERE amount IS NOT NULL AND amount_parsed IS NULL) invalid_amount,count(*) FILTER(WHERE cpv_valid IS NULL) missing_or_invalid_cpv,count(*) FILTER(WHERE transaction_date IS NULL) missing_transaction_date FROM ready'
            )
            .fetchdf()
            .to_dict("records")[0],
        }
        if audit["quality"]["rows"] != t["rows"]:
            raise ValueError("Row count mismatch")
        audits.append(audit)
        print(
            f"[{index}/{len(tables)}] {t['year']} {t['quarter']} {t['record_type']}: {t['rows']:,}",
            flush=True,
        )
        (out / "progress.json").write_text(
            json.dumps(
                {
                    "processed_resources": len(audits),
                    "input_rows": sum(x["input_rows"] for x in audits),
                },
                indent=2,
            )
        )
    print("Creating normalized entities and quality views...", flush=True)
    c.execute("""CREATE TABLE organizations AS WITH occurrences AS (
  SELECT authority_id id,authority_name AS name,authority_id_normalized identifier,'RO' country FROM staging WHERE authority_id IS NOT NULL
  UNION ALL SELECT supplier_id,supplier_name,supplier_id_normalized,supplier_country_normalized FROM staging WHERE supplier_id IS NOT NULL
 ), names AS (SELECT id,name,identifier,country,count(*) frequency FROM occurrences GROUP BY ALL), ranked AS (
 SELECT *,row_number() OVER(PARTITION BY id ORDER BY frequency DESC,name,identifier,country) rn FROM names)
 SELECT id organization_id,name,identifier, country identifier_country,NULL::VARCHAR legal_form,NULL::VARCHAR county,'unresolved' identity_status FROM ranked WHERE rn=1""")
    c.execute("""CREATE TABLE organization_name_variants AS SELECT authority_id organization_id,authority_name name_source,count(*) occurrences FROM staging WHERE authority_id IS NOT NULL GROUP BY ALL
 UNION ALL SELECT supplier_id,supplier_name,count(*) FROM staging WHERE supplier_id IS NOT NULL GROUP BY ALL""")
    source_rows = []
    for t in tables:
        r = resources[t["source_resource_id"]]
        source_rows.append(
            (
                r["resource_id"],
                r["package_id"],
                Path(r["path"]).name,
                r["url"],
                packages[r["package_id"]]["license_title"],
                int(r["year"]),
                r["quarter"],
            )
        )
    c.execute(
        "CREATE TABLE source_resources(source_resource_id VARCHAR,package_id VARCHAR,source_file VARCHAR,source_url VARCHAR,license_title VARCHAR,source_year INTEGER,source_period VARCHAR)"
    )
    c.executemany("INSERT INTO source_resources VALUES (?,?,?,?,?,?,?)", source_rows)
    c.execute(
        "CREATE TABLE cpv_categories AS SELECT DISTINCT cpv_valid cpv_code,'unknown' scheme_version,NULL::VARCHAR canonical_label FROM staging WHERE cpv_valid IS NOT NULL"
    )
    c.execute("""CREATE TABLE procurement_records AS SELECT record_id,source_resource_id,source_sheet,source_row_number,parsed_file_row_number,
 authority_id,authority_name authority_name_source,record_type,reference procurement_reference,
 published_date published_at_source,coalesce(award_date,completion_date,contract_date) contract_or_completion_date_source,
 title,cpv_valid cpv_code,CASE WHEN cpv_valid IS NOT NULL THEN 'unknown' END cpv_scheme_version,
 cpv_label_actual cpv_label_source,contract_type,procedure_type,
 CASE WHEN try_cast(number_of_offers AS BIGINT)>=0 AND regexp_full_match(number_of_offers,'[0-9]+') THEN try_cast(number_of_offers AS BIGINT) END number_of_offers,
 amount amount_source,currency_normalized currency_source,amount_parsed amount_decimal,
 published_date_parsed published_at,contract_date_parsed contract_date,award_date_parsed award_date,completion_date_parsed completion_date,
 transaction_date,date_basis,notice award_notice_reference,lot lot_number,source_fingerprint,
 CASE WHEN row_number() OVER(PARTITION BY source_fingerprint ORDER BY record_id)>1 THEN min(record_id) OVER(PARTITION BY source_fingerprint) END exact_duplicate_of
 FROM staging""")
    c.execute(
        "CREATE TABLE procurement_suppliers AS SELECT record_id,supplier_id,supplier_name supplier_name_source FROM staging WHERE supplier_id IS NOT NULL"
    )
    c.execute(
        "CREATE TABLE procurement_items(item_id VARCHAR,record_id VARCHAR,description VARCHAR,quantity DECIMAL(28,6),quantity_unit VARCHAR,unit_price DECIMAL(28,6),currency VARCHAR,evidence_reference VARCHAR)"
    )
    cutoff = as_of.isoformat()
    c.execute(f"""CREATE TABLE record_quality AS SELECT r.record_id,
   r.authority_id IS NULL missing_authority,r.amount_decimal IS NULL invalid_or_missing_amount,
   r.amount_decimal<=0 nonpositive_amount,r.cpv_code IS NULL missing_or_invalid_cpv,
   r.transaction_date IS NULL missing_transaction_date,
   r.transaction_date>{lit(cutoff)}::DATE OR r.transaction_date<'2005-07-01'::DATE date_out_of_supported_range,
   r.exact_duplicate_of IS NOT NULL exact_duplicate,
   coalesce(r.authority_id IS NOT NULL AND r.amount_decimal>0 AND r.transaction_date BETWEEN '2005-07-01'::DATE AND {lit(cutoff)}::DATE AND r.exact_duplicate_of IS NULL,FALSE) AS usable_for_value_analysis
   FROM procurement_records r""")
    c.execute(
        "CREATE VIEW procurement_records_clean AS SELECT r.* FROM procurement_records r JOIN record_quality q USING(record_id) WHERE q.usable_for_value_analysis"
    )
    c.execute(
        "CREATE VIEW procurement_records_ml AS SELECT * FROM procurement_records_clean WHERE cpv_code IS NOT NULL"
    )
    # Keep staging for provenance inspections and separate uncertainty from cleaned views.
    c.execute("CHECKPOINT")
    totals = {
        name: c.execute(f"SELECT count(*) FROM {name}").fetchone()[0]
        for name in (
            "source_resources",
            "organizations",
            "cpv_categories",
            "procurement_records",
            "procurement_suppliers",
            "procurement_items",
            "procurement_records_clean",
            "procurement_records_ml",
        )
    }
    if totals["procurement_records"] != sum(x["input_rows"] for x in audits):
        raise ValueError("Total input row count changed")
    for child, fk, parent, pk in [
        ("procurement_records", "authority_id", "organizations", "organization_id"),
        ("procurement_records", "source_resource_id", "source_resources", "source_resource_id"),
        ("procurement_suppliers", "supplier_id", "organizations", "organization_id"),
        ("procurement_suppliers", "record_id", "procurement_records", "record_id"),
    ]:
        bad = c.execute(
            f"SELECT count(*) FROM {child} a LEFT JOIN {parent} b ON a.{fk}=b.{pk} WHERE a.{fk} IS NOT NULL AND b.{pk} IS NULL"
        ).fetchone()[0]
        if bad:
            raise ValueError(f"{child}.{fk} has {bad} unresolved references")
    quality = (
        c.execute(
            "SELECT "
            + ",".join(
                f"count(*) FILTER(WHERE {ident(k)}) AS {ident(k)}"
                for k in (
                    "missing_authority",
                    "invalid_or_missing_amount",
                    "nonpositive_amount",
                    "missing_or_invalid_cpv",
                    "missing_transaction_date",
                    "date_out_of_supported_range",
                    "exact_duplicate",
                    "usable_for_value_analysis",
                )
            )
            + " FROM record_quality"
        )
        .fetchdf()
        .to_dict("records")[0]
    )
    years = (
        c.execute(
            'SELECT s.source_year,r.record_type,count(*) AS "rows",count(*) FILTER(WHERE q.usable_for_value_analysis) usable_rows FROM procurement_records r JOIN source_resources s USING(source_resource_id) JOIN record_quality q USING(record_id) GROUP BY ALL ORDER BY 1,2'
        )
        .fetchdf()
        .to_dict("records")
    )
    result = {
        "status": "canonicalized_local_internal",
        "as_of": cutoff,
        "manifest_resources": len(expected_ids),
        "source_manifest_sha256": digest(ROOT / "data/source_manifest.json"),
        "created_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "tables": totals,
        "quality": quality,
        "per_year": years,
        "resources": audits,
        "runtime_seconds": round(time.time() - started, 2),
        "privacy": "INTERNAL ONLY: supplier and institution identities retained locally; full dataset not reviewed for public release.",
        "limitations": [
            "Counts represent source rows, not unique economic purchases.",
            "Exact source-row duplicates flagged; economic near-duplicates are not automatically removed.",
            "Organization identifiers normalized syntactically only; identities and legal form are unresolved.",
            "CPV syntax validated; taxonomy versions and historical label-only codes are unresolved.",
            "No purchased quantity inferred; item table remains empty.",
            "Numeric amounts use DECIMAL(28,6); raw strings retained.",
            "Slash date locale requires unambiguous examples within each source field.",
        ],
    }
    (out / "dataset_report.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    (out / "field-provenance.json").write_text(
        json.dumps(
            {x["resource_id"]: x["field_mapping"] for x in audits}, ensure_ascii=False, indent=2
        )
    )
    c.close()
    print(
        json.dumps(
            {"tables": totals, "quality": quality, "runtime_seconds": result["runtime_seconds"]},
            indent=2,
        ),
        flush=True,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "data/processed/unified-v1")
    parser.add_argument("--limit-resources", type=int)
    parser.add_argument(
        "--as-of",
        type=dt.date.fromisoformat,
        default=V1_CUTOFF,
        help="Last eligible transaction date, YYYY-MM-DD (default: %(default)s)",
    )
    args = parser.parse_args()
    build(args.output, args.limit_resources, args.as_of)


if __name__ == "__main__":
    main()
