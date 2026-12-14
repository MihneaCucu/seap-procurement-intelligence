"""Audit all records against official CPV/ONRC sources and screen personal data.

Adds audit tables and presentation views to the LOCAL database. No approximate
match is deleted automatically and no claim of full anonymization is made.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import re
import time
import unicodedata
import xml.etree.ElementTree as ET
from pathlib import Path

import duckdb
import openpyxl
import pyarrow as pa

ROOT = Path(__file__).resolve().parents[1]
EMAIL = r"(?i)[A-Z0-9._%+\-]+@[A-Z0-9.\-]+\.[A-Z]{2,}"
PHONE = r"(^|[^0-9])(\+40|0040|0)[ .()-]*[237]([ .()-]*[0-9]){8}([^0-9]|$)"
PERSON_ID = r"(^|[^0-9])[1-8][0-9]{12}([^0-9]|$)"
IBAN = r"(?i)(^|[^A-Z0-9])RO[0-9]{2}[ ]*[A-Z]{4}([ ]*[A-Z0-9]){16}([^A-Z0-9]|$)"
CONTEXT = r"(?i)(CNP|PERSOANA DE CONTACT|DATE PERSONALE|DOMICILIU|\bSTRADA\b|\bSTR[.][ ]|\bBD[.][ ]|\bBULEVARDUL\b|\bALEEA\b|\bSOSEAUA\b|\bSOS[.][ ])"
PERSON_HINT = r"(?i)(^|[^A-Z])(P[ .]*F[ .]*A|II|IF|PERSOANA FIZICA|CABINET INDIVIDUAL)([^A-Z]|$)"
PERSON_FORMS = ("PFA", "II", "IF", "PF", "AF")
LEGAL_FORMS = ("SRL", "SA", "SNC", "SCS", "SCA", "RA", "CA", "SC", "OCR", "OCC", "OCM", "OC2")


def literal(x):
    return "'" + str(x).replace("'", "''") + "'"


def name_expr(x):
    normalized = (
        f"trim(regexp_replace(strip_accents(upper(coalesce({x},''))),'[^A-Z0-9]+',' ','g'))"
    )
    return f"trim(regexp_replace(regexp_replace({normalized},'^(SC |S C |SOCIETATEA )',''),' (S R L|S A|SRL|SA|PFA|P F A|II|IF|PERSOANA FIZICA AUTORIZATA)$',''))"


def label_key(x):
    normalized = unicodedata.normalize("NFKD", x or "").encode("ascii", "ignore").decode().lower()
    normalized = re.sub(r"\(\s*rev\s*\.?\s*2\s*\)", "", normalized)
    return re.sub(r"[^a-z0-9]+", " ", normalized).strip()


def official_cpv(directory):
    root = ET.parse(directory / "cpv-2008.xml").getroot()
    rows = []
    for node in root.findall("CPV"):
        labels = {text.attrib["LANG"]: text.text for text in node.findall("TEXT")}
        code = node.attrib["CODE"]
        if not re.fullmatch(r"\d{8}-\d", code):
            continue
        rows.append(
            {
                "cpv_code": code,
                "scheme_version": "2008",
                "label_ro": labels.get("RO"),
                "label_en": labels.get("EN"),
                "label_key": label_key(labels.get("RO")),
                "source_url": "https://ted.europa.eu/documents/d/ted/cpv_2008_xml",
            }
        )
    book = openpyxl.load_workbook(
        directory / "cpv-correspondence.xlsx", read_only=True, data_only=True
    )
    legacy = {}
    for index, sheet in enumerate(book):
        offset = 0 if index == 0 else 2
        for row in sheet.iter_rows(min_row=2, max_col=4, values_only=True):
            code = row[offset]
            label = row[offset + 1]
            if isinstance(code, str) and re.fullmatch(r"\d{8}-\d", code):
                legacy.setdefault(code, label)
    book.close()
    for code, label in sorted(legacy.items()):
        rows.append(
            {
                "cpv_code": code,
                "scheme_version": "2003",
                "label_ro": None,
                "label_en": label,
                "label_key": None,
                "source_url": "https://ted.europa.eu/documents/d/ted/correspondance_2003-2007_en",
            }
        )
    return rows


def create_privacy_checks(c):
    text_expr = "concat_ws(' ',title,procurement_reference,cpv_label_source,authority_name_source,award_notice_reference,lot_number,contract_type,procedure_type)"
    c.execute(f"""CREATE OR REPLACE TABLE privacy_record_checks AS SELECT record_id,
 regexp_matches({text_expr},{literal(EMAIL)}) email_pattern,
 regexp_matches({text_expr},{literal(PHONE)}) phone_pattern,
 regexp_matches({text_expr},{literal(PERSON_ID)}) possible_person_identifier,
 regexp_matches({text_expr},{literal(IBAN)}) possible_bank_account,
 regexp_matches({text_expr},{literal(CONTEXT)}) person_context
 FROM procurement_records""")


def reference_scheme_sql(alias="v"):
    return f"CASE WHEN {alias}.recovered_code IS NOT NULL THEN '2008' WHEN {alias}.reference_date<'2008-09-17'::DATE AND {alias}.legacy_code IS NOT NULL THEN '2003' WHEN {alias}.reference_date>='2008-09-17'::DATE AND {alias}.current_code IS NOT NULL THEN '2008' END"


def create_screened_views(c):
    unsafe = "(p.email_pattern OR p.phone_pattern OR p.possible_person_identifier OR p.possible_bank_account OR p.person_context)"
    # Drop original free-text copies from this screened projection. Source tables remain internal.
    excluded = "title,cpv_code,cpv_label_source,procurement_reference,authority_name_source,authority_name,published_at_source,contract_or_completion_date_source,amount_source,award_notice_reference,lot_number,contract_type,procedure_type"
    masked = ",".join(
        f"CASE WHEN {unsafe} THEN NULL ELSE r.{field} END AS {field}"
        for field in (
            "title",
            "procurement_reference",
            "authority_name",
            "award_notice_reference",
            "lot_number",
            "contract_type",
            "procedure_type",
        )
    )
    c.execute(f"""CREATE OR REPLACE VIEW procurement_analysis_refined AS
 SELECT r.* EXCLUDE({excluded}),{masked},
 coalesce(r.cpv_code,v.recovered_code) cpv_code,
 CASE WHEN v.recovered_code IS NOT NULL THEN 'official_unique_label_derived' ELSE 'source' END cpv_code_origin,
 coalesce(ref.label_ro,ref.label_en) cpv_label,
 v.validation_status cpv_validation_status,
 {reference_scheme_sql()} cpv_reference_scheme,
 {unsafe} text_withheld_for_review
 FROM procurement_analysis r JOIN privacy_record_checks p USING(record_id) JOIN cpv_validation v USING(record_id)
 LEFT JOIN cpv_reference ref ON ref.cpv_code=coalesce(r.cpv_code,v.recovered_code)
 AND ref.scheme_version={reference_scheme_sql()}""")
    c.execute(f"""CREATE OR REPLACE VIEW supplier_analysis_screened AS
 SELECT s.record_id,s.supplier_id,
 CASE WHEN o.validation_status='supported_legal_entity' AND NOT coalesce(o.person_name_hint,FALSE)
 AND NOT regexp_matches(coalesce(o.registry_name,''),{literal(EMAIL)})
 AND NOT regexp_matches(coalesce(o.registry_name,''),{literal(PHONE)}) THEN o.registry_name END supplier_name,
 CASE WHEN o.validation_status='supported_legal_entity' AND NOT coalesce(o.person_name_hint,FALSE)
 AND NOT regexp_matches(coalesce(o.registry_name,''),{literal(EMAIL)})
 AND NOT regexp_matches(coalesce(o.registry_name,''),{literal(PHONE)}) THEN o.identifier END supplier_identifier,
 o.validation_status,o.legal_form,o.snapshot_date
 FROM procurement_suppliers s JOIN organization_registry_checks o ON o.organization_id=s.supplier_id""")


def create_derived_views(c):
    c.execute("""CREATE OR REPLACE TABLE organization_resolution_map AS
 SELECT o.organization_id original_organization_id,
 CASE WHEN x.validation_status IN ('supported_legal_entity','supported_person_form') THEN 'ONRC:'||x.identifier ELSE 'UNRESOLVED:'||o.organization_id END canonical_organization_id,
 CASE WHEN x.validation_status IN ('supported_legal_entity','supported_person_form') THEN x.registry_name ELSE o.name END canonical_name_snapshot,
 x.validation_status,x.snapshot_date
 FROM organizations o JOIN organization_registry_checks x USING(organization_id)""")
    c.execute("""CREATE OR REPLACE VIEW organizations_canonical AS
 SELECT canonical_organization_id,min(canonical_name_snapshot) name_snapshot,min(validation_status) identity_basis,min(snapshot_date) snapshot_date,
 count(*) source_organization_variants FROM organization_resolution_map GROUP BY canonical_organization_id""")
    c.execute("""CREATE OR REPLACE VIEW procurement_suppliers_resolved AS SELECT DISTINCT s.record_id,m.canonical_organization_id,s.supplier_id original_supplier_id
 FROM procurement_suppliers s JOIN organization_resolution_map m ON m.original_organization_id=s.supplier_id""")
    c.execute("""CREATE OR REPLACE TABLE duplicate_record_flags AS
 SELECT record_id,count(*) candidate_pairs,bool_or(high_priority) has_high_priority_candidate
 FROM (SELECT record_id_a record_id,review_priority='high_priority_review' high_priority FROM approximate_duplicate_candidates
 UNION ALL SELECT record_id_b,review_priority='high_priority_review' FROM approximate_duplicate_candidates) GROUP BY record_id""")
    c.execute("""CREATE OR REPLACE VIEW procurement_records_ml_v2 AS SELECT * FROM procurement_analysis_refined
 WHERE cpv_code IS NOT NULL AND cpv_reference_scheme IS NOT NULL AND NOT text_withheld_for_review
 AND cpv_validation_status IN ('known_cpv2008','known_in_both_versions','known_legacy2003','recovered_unique_rev2_label')""")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--dataset", type=Path, default=ROOT / "data/processed/unified-v1")
    a = p.parse_args()
    out = a.dataset
    start = time.time()
    ref = ROOT / "data/raw/reference"
    manifest = json.loads((ref / "validation_manifest.json").read_text())
    for name in ("onrc", "cpv2008", "cpv2003_crosswalk"):
        source = ROOT / manifest[name]["path"]
        h = hashlib.sha256()
        with source.open("rb") as f:
            for block in iter(lambda: f.read(4 * 1024 * 1024), b""):
                h.update(block)
        if h.hexdigest() != manifest[name]["sha256"]:
            raise ValueError("Reference checksum mismatch: " + name)
    if (
        hashlib.sha256((ref / "cpv-2008.xml").read_bytes()).hexdigest()
        != manifest["cpv_xml_sha256"]
    ):
        raise ValueError("CPV XML checksum mismatch")
    if not (out / "procurement.duckdb").is_file():
        raise FileNotFoundError(out / "procurement.duckdb")
    c = duckdb.connect(str(out / "procurement.duckdb"))
    c.execute("SET threads=4")
    c.execute("SET memory_limit='3GB'")
    print("Validating organizations against ONRC snapshot...", flush=True)
    # Project only company basics. Addresses, web contacts and representatives stay outside the database.
    path = ROOT / manifest["onrc"]["path"]
    c.execute(
        f"""CREATE OR REPLACE TABLE onrc_reference AS SELECT
 nullif(ltrim(trim(CUI),'0'),'') identifier,DENUMIRE registry_name,FORMA_JURIDICA legal_form,
 COD_INMATRICULARE registration_number,DATA_INMATRICULARE registration_date_source,
 {literal(manifest["onrc"]["snapshot_date"])}::DATE snapshot_date,
 {name_expr("DENUMIRE")} normalized_name
 FROM read_csv(?,delim='^',header=true,all_varchar=true) WHERE regexp_full_match(trim(CUI),'[0-9]{{2,10}}')""",
        [str(path)],
    )
    c.execute("""CREATE OR REPLACE TEMP TABLE registry_identifiers AS SELECT identifier,count(*) registry_rows,
 min(registry_name) registry_name,min(legal_form) legal_form,min(normalized_name) normalized_name
 FROM onrc_reference GROUP BY identifier""")
    forms = ",".join(literal(x) for x in PERSON_FORMS)
    legal = ",".join(literal(x) for x in LEGAL_FORMS)
    c.execute(f"""CREATE OR REPLACE TABLE organization_registry_checks AS WITH joined AS (
 SELECT o.organization_id,o.name,o.identifier,o.identifier_country,
 coalesce(r.registry_rows,0) registry_rows,r.registry_name,r.legal_form,
 jaro_winkler_similarity({name_expr("o.name")},coalesce(r.normalized_name,'')) name_similarity,
 regexp_matches(coalesce(o.name,''),{literal(PERSON_HINT)}) person_name_hint,
 r.legal_form IN ({forms}) registry_person_form,
 {literal(manifest["onrc"]["snapshot_date"])}::DATE snapshot_date
 FROM organizations o LEFT JOIN registry_identifiers r ON o.identifier=r.identifier)
 SELECT *,CASE WHEN identifier IS NULL THEN 'missing_identifier'
 WHEN identifier_country NOT IN ('RO','UNKNOWN') THEN 'foreign_not_checked'
 WHEN registry_rows=0 THEN 'not_found_in_snapshot'
 WHEN registry_rows>1 THEN 'ambiguous_registry_identifier'
 WHEN name_similarity < CASE WHEN identifier_country='RO' THEN 0.90 ELSE 0.98 END THEN 'identifier_found_name_review'
 WHEN registry_person_form THEN 'supported_person_form'
 WHEN legal_form IN ({legal}) THEN 'supported_legal_entity'
 ELSE 'identifier_found_form_review' END validation_status
 FROM joined""")
    print("Matching CPV codes to official 2008 and legacy vocabularies...", flush=True)
    cpv = official_cpv(ref)
    c.register("cpv_input", pa.Table.from_pylist(cpv))
    c.execute("CREATE OR REPLACE TABLE cpv_reference AS SELECT * FROM cpv_input")
    # A resource may lack a CPV label column. Keep an empty, typed table in that case.
    labels = c.execute(
        "SELECT DISTINCT cpv_label_source FROM procurement_records WHERE cpv_label_source IS NOT NULL"
    ).fetchall()
    label_rows = [{"label_source": label, "label_key": label_key(label)} for (label,) in labels]
    c.register(
        "label_input",
        pa.Table.from_pylist(
            label_rows,
            schema=pa.schema([("label_source", pa.string()), ("label_key", pa.string())]),
        ),
    )
    c.execute("CREATE OR REPLACE TEMP TABLE source_labels AS SELECT * FROM label_input")
    c.execute(
        """CREATE OR REPLACE TEMP TABLE label_lookup AS SELECT label_key,min(cpv_code) cpv_code,count(*) code_count FROM cpv_reference WHERE scheme_version='2008' AND nullif(label_key,'') IS NOT NULL GROUP BY label_key"""
    )
    c.execute("""CREATE OR REPLACE TABLE cpv_validation AS WITH matches AS (
 SELECT r.record_id,r.cpv_code source_code,r.cpv_label_source,
 coalesce(r.published_at,r.transaction_date) reference_date,
 current.cpv_code current_code,current.label_ro current_label,
 legacy.cpv_code legacy_code,legacy.label_en legacy_label,
 by_prefix.cpv_code prefix_suggestion,
 CASE WHEN r.cpv_code IS NULL AND l.code_count=1 AND regexp_matches(coalesce(r.cpv_label_source,''),'(?i)rev[ .]*2')
 AND coalesce(r.published_at,r.transaction_date)>='2008-09-17'::DATE THEN l.cpv_code END recovered_code
 FROM procurement_records r
 LEFT JOIN cpv_reference current ON current.cpv_code=r.cpv_code AND current.scheme_version='2008'
 LEFT JOIN cpv_reference legacy ON legacy.cpv_code=r.cpv_code AND legacy.scheme_version='2003'
 LEFT JOIN cpv_reference by_prefix ON substr(by_prefix.cpv_code,1,8)=substr(r.cpv_code,1,8) AND by_prefix.scheme_version='2008'
 LEFT JOIN source_labels s ON s.label_source=r.cpv_label_source
 LEFT JOIN label_lookup l ON l.label_key=s.label_key)
 SELECT *,CASE WHEN recovered_code IS NOT NULL THEN 'recovered_unique_rev2_label'
 WHEN source_code IS NULL THEN 'missing_code_unresolved'
 WHEN current_code IS NOT NULL AND legacy_code IS NOT NULL THEN 'known_in_both_versions'
 WHEN current_code IS NOT NULL AND reference_date<'2008-09-17'::DATE THEN 'cpv2008_before_effective_date_review'
 WHEN current_code IS NOT NULL THEN 'known_cpv2008'
 WHEN legacy_code IS NOT NULL AND reference_date>='2008-09-17'::DATE THEN 'legacy_code_after_2008_review'
 WHEN legacy_code IS NOT NULL THEN 'known_legacy2003'
 WHEN prefix_suggestion IS NOT NULL THEN 'check_digit_or_version_review'
 ELSE 'not_in_reference_catalogs' END validation_status
 FROM matches""")
    c.execute(
        """CREATE OR REPLACE TABLE cpv_validated_categories AS SELECT cpv_code,scheme_version,label_ro,label_en,source_url FROM cpv_reference"""
    )
    print("Screening text fields for personal/contact identifiers...", flush=True)
    create_privacy_checks(c)
    create_screened_views(c)
    print("Blocking approximate-duplicate candidates (maximum 20 records per block)...", flush=True)
    c.execute("""CREATE OR REPLACE TEMP TABLE dedup_features AS SELECT r.record_id,r.authority_id,
 CASE WHEN o.validation_status IN ('supported_legal_entity','supported_person_form') THEN 'ONRC:'||o.identifier ELSE s.supplier_id END supplier_key,
 r.record_type,r.transaction_date,r.currency_source,round(r.amount_decimal,2) rounded_amount,r.amount_decimal,
 coalesce(r.cpv_code,v.recovered_code,'') cpv_key,
 regexp_replace(upper(coalesce(r.procurement_reference,'')),'[^A-Z0-9]','','g') reference_key,
 coalesce(r.lot_number,'') lot_key,coalesce(r.award_notice_reference,'') notice_key,
 regexp_replace(strip_accents(upper(coalesce(r.title,''))),'[^A-Z0-9]','','g') title_key
 FROM procurement_records_clean r JOIN procurement_suppliers s USING(record_id)
 JOIN organization_registry_checks o ON o.organization_id=s.supplier_id JOIN cpv_validation v USING(record_id)""")
    c.execute("""CREATE OR REPLACE TEMP TABLE dedup_blocks AS SELECT authority_id,supplier_key,record_type,transaction_date,currency_source,rounded_amount,cpv_key,lot_key,count(*) block_size
 FROM dedup_features GROUP BY ALL HAVING count(*)>1""")
    block_keys = "authority_id,supplier_key,record_type,transaction_date,currency_source,rounded_amount,cpv_key,lot_key"
    c.execute(
        f"""CREATE OR REPLACE TEMP TABLE bounded_features AS SELECT f.* FROM dedup_features f JOIN dedup_blocks b USING({block_keys}) WHERE b.block_size<=20"""
    )
    c.execute(f"""CREATE OR REPLACE TABLE approximate_duplicate_candidates AS WITH pairs AS (
 SELECT a.record_id record_id_a,b.record_id record_id_b,a.reference_key<>'' AND a.reference_key=b.reference_key same_reference,
 a.notice_key=b.notice_key same_notice,a.amount_decimal=b.amount_decimal same_exact_amount,
 a.title_key=b.title_key AND length(a.title_key)>=12 same_title,
 CASE WHEN length(a.title_key)>=12 AND length(b.title_key)>=12 THEN jaro_winkler_similarity(left(a.title_key,1000),left(b.title_key,1000)) ELSE 0 END title_similarity,
 abs(a.amount_decimal-b.amount_decimal) amount_difference
 FROM bounded_features a JOIN bounded_features b USING({block_keys}) WHERE a.record_id<b.record_id)
 SELECT *,CASE WHEN same_reference AND same_notice AND same_exact_amount AND (same_title OR title_similarity>=0.98) THEN 'high_priority_review'
 WHEN same_reference AND same_notice THEN 'reference_match_review' ELSE 'similar_purchase_review' END review_priority,
 'unreviewed' review_status,NULL::VARCHAR review_decision
 FROM pairs WHERE (same_reference AND same_notice) OR title_similarity>=0.98 OR same_title""")
    create_derived_views(c)
    c.execute("""CREATE OR REPLACE VIEW presentation_aggregates AS SELECT r.source_year,r.record_type,r.cpv_code,r.cpv_label,count(*) record_count,sum(r.amount_eur)::DECIMAL(38,6) total_value_eur
 FROM procurement_analysis_refined r GROUP BY ALL HAVING count(*)>=5""")
    # No individual raw title, organization name, supplier identifier or reference is exported in the aggregate.
    counts = {
        name: c.execute(f"SELECT count(*) FROM {name}").fetchone()[0]
        for name in (
            "onrc_reference",
            "organization_registry_checks",
            "cpv_reference",
            "cpv_validation",
            "privacy_record_checks",
            "approximate_duplicate_candidates",
            "presentation_aggregates",
        )
    }

    def group(table):
        return dict(
            c.execute(
                f"SELECT validation_status,count(*) FROM {table} GROUP BY 1 ORDER BY 2 DESC, 1"
            ).fetchall()
        )

    privacy = {
        flag: c.execute(f"SELECT count(*) FROM privacy_record_checks WHERE {flag}").fetchone()[0]
        for flag in (
            "email_pattern",
            "phone_pattern",
            "possible_person_identifier",
            "possible_bank_account",
            "person_context",
        )
    }
    privacy["records_with_any_signal"] = c.execute(
        "SELECT count(*) FROM privacy_record_checks WHERE email_pattern OR phone_pattern OR possible_person_identifier OR possible_bank_account OR person_context"
    ).fetchone()[0]
    candidate_counts = dict(
        c.execute(
            "SELECT review_priority,count(*) FROM approximate_duplicate_candidates GROUP BY 1 ORDER BY 1"
        ).fetchall()
    )
    checks = {
        "cpv_audit_preserves_all_records": counts["cpv_validation"]
        == c.execute("SELECT count(*) FROM procurement_records").fetchone()[0],
        "privacy_audit_preserves_all_records": counts["privacy_record_checks"]
        == counts["cpv_validation"],
        "refined_view_preserves_analytical_rows": c.execute(
            "SELECT count(*) FROM procurement_analysis_refined"
        ).fetchone()[0]
        == c.execute("SELECT count(*) FROM procurement_analysis").fetchone()[0],
        "no_self_or_reverse_duplicate_pairs": c.execute(
            "SELECT count(*)=0 FROM approximate_duplicate_candidates WHERE record_id_a>=record_id_b"
        ).fetchone()[0],
        "screened_free_text_withheld": c.execute(
            "SELECT count(*)=0 FROM procurement_analysis_refined WHERE text_withheld_for_review AND (title IS NOT NULL OR procurement_reference IS NOT NULL OR authority_name IS NOT NULL OR award_notice_reference IS NOT NULL OR lot_number IS NOT NULL OR contract_type IS NOT NULL OR procedure_type IS NOT NULL)"
        ).fetchone()[0],
        "screened_suppliers_withheld_unless_supported_company": c.execute(
            "SELECT count(*)=0 FROM supplier_analysis_screened WHERE validation_status<>'supported_legal_entity' AND (supplier_name IS NOT NULL OR supplier_identifier IS NOT NULL)"
        ).fetchone()[0],
    }
    if not all(checks.values()):
        raise ValueError(checks)
    output = {
        "created_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "script_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "runtime_seconds": round(time.time() - start, 2),
        "tables": counts,
        "organization_status": group("organization_registry_checks"),
        "cpv_status": group("cpv_validation"),
        "privacy_signals": privacy,
        "duplicate_candidate_priorities": candidate_counts,
        "records_in_approximate_candidate_pairs": c.execute(
            "SELECT count(*) FROM duplicate_record_flags"
        ).fetchone()[0],
        "canonical_organizations": c.execute(
            "SELECT count(*) FROM organizations_canonical"
        ).fetchone()[0],
        "ml_v2_rows": c.execute("SELECT count(*) FROM procurement_records_ml_v2").fetchone()[0],
        "oversized_duplicate_blocks_not_paired": c.execute(
            "SELECT count(*) FROM dedup_blocks WHERE block_size>20"
        ).fetchone()[0],
        "checks": checks,
        "onrc_snapshot_date": manifest["onrc"]["snapshot_date"],
        "screened_analytical_rows_withheld": c.execute(
            "SELECT count(*) FROM procurement_analysis_refined WHERE text_withheld_for_review"
        ).fetchone()[0],
        "supplier_rows_withheld": c.execute(
            "SELECT count(*) FROM supplier_analysis_screened WHERE supplier_name IS NULL"
        ).fetchone()[0],
        "source_manifest": str((ref / "validation_manifest.json").relative_to(ROOT)),
        "limitations": [
            "ONRC matches are to a 2026 snapshot, not a historical legal certificate.",
            "Text screening is pattern-based; unknown personal names require manual review.",
            "Approximate candidates are not confirmed duplicates and are not automatically removed.",
            "Near-duplicate blocking requires same day, authority, supplier, currency, rounded amount, CPV and lot; it is not exhaustive.",
            "CPV label recovery requires a unique official match, explicit Rev.2 marker and an eligible reference date; original codes are retained.",
        ],
    }
    (out / "refinement_report.json").write_text(
        json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    directory = out / "refinement"
    directory.mkdir(exist_ok=True)
    for name in (
        "organization_registry_checks",
        "cpv_reference",
        "cpv_validation",
        "privacy_record_checks",
        "approximate_duplicate_candidates",
        "duplicate_record_flags",
        "organization_resolution_map",
    ):
        c.execute(
            f"COPY {name} TO ? (FORMAT PARQUET,COMPRESSION ZSTD)",
            [str(directory / f"{name}.parquet")],
        )
    c.execute(
        "COPY presentation_aggregates TO ? (HEADER,FORMAT CSV)",
        [str(directory / "presentation_aggregates.csv")],
    )
    c.execute("CHECKPOINT")
    c.close()
    print(json.dumps(output, ensure_ascii=False, indent=2), flush=True)


if __name__ == "__main__":
    main()
