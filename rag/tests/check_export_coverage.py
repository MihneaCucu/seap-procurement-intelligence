"""Optional read-only answer checks on a local Q1–Q3 2026 direct-purchase export.

Run python3 -m rag.tests.check_export_coverage PATH_TO_PARQUET [--workbook ORIGINAL_XLSX_OR_ODS].
This test supplies preselected records. It measures neither search nor model quality.
"""
import argparse
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
import hashlib
import json
from pathlib import Path
import re
import unicodedata

from rag.answer import answer_question
from rag.provenance import PILOT

# Q1 and Q2 records use completion dates, not award dates. Neither is used to infer prices.
QUARTERS = {
    "5bcff70e-a97d-494d-a028-ac031b431dae": (1, "Data finalizare", "CUI autoritate contractanta"),
    "5ea63810-6fbd-489c-aa41-0b0852a2902e": (2, "Data finalizare", "CUI autoritate contractanta"),
    "57dc5b3c-137e-4566-ac7f-ab0fa5f38280": (3, "Data atribuire", "CUI"),
}
URL = "https://data.gov.ro/dataset/e8d22de4-f8ce-4b42-8561-98d2481ddef9/resource/"
CPVS = {"30197630-1", "30197642-8", "30197643-5", "30199000-0"}
COLUMNS = ["Numar achizitie directa", "Data atribuire", "Valoare achizitie (RON)",
           "source_resource_id", "source_sheet", "Autoritate contractanta", "CUI",
           "Cod CPV", "Denumire achizitie"]


def candidate(title):
    words = "".join(c for c in unicodedata.normalize("NFD", title.lower()) if not unicodedata.combining(c))
    return (re.search(r"\bh[ai]rtie\b", words) and re.search(r"\ba\s*-?\s*4\b", words)
            and re.search(r"\b80\s*(?:g|gr|grmp|gmp)\b", words)
            and re.search(r"\b500\s*(?:coli|foi)\b", words)
            and not re.search("toner|cartus|dosar|capsator|papetarie|birotica|plicur|biblioraft", words))


def read_export(path):
    import pyarrow as pa
    import pyarrow.compute as pc
    import pyarrow.parquet as pq

    data = pq.ParquetFile(path)
    resource = next(data.iter_batches(batch_size=1, columns=["source_resource_id"]))[0][0].as_py()
    quarter, date_column, cui_column = QUARTERS[resource]
    columns = COLUMNS.copy()
    columns[1], columns[6] = date_column, cui_column
    chosen = {}
    offset = 1  # source_row_number counts data rows. Excel also has a header.
    for batch in data.iter_batches(columns=columns):
        if batch[3].unique().to_pylist() != [resource] or batch[4].unique().to_pylist() != ["Sheet1"]:
            raise ValueError("Expected the original Q1–Q3 2026 export, Sheet1, in source order")
        for i in pc.indices_nonzero(pc.is_in(batch[7], value_set=pa.array(sorted(CPVS)))).to_pylist():
            ref, stamp, value, _, _, buyer, cui, _, title = (col[i].as_py() for col in batch.columns)
            if (ref in PILOT or not re.fullmatch(r"DA[0-9]+", ref or "") or not stamp or not buyer or not cui
                    or not re.fullmatch(r"\d+(?:\.\d+)?", value or "") or not candidate(title or "")):
                continue
            day = date.fromisoformat(stamp[:10])
            if day.year == 2026 and (day.month - 1) // 3 + 1 == quarter:
                chosen.setdefault(ref, (offset+i, stamp[:10], Decimal(value), buyer, cui))
        offset += batch.num_rows

    # Check every occurrence of each DA, even rows excluded by the title/CPV filters.
    conflicts = set()
    occurrences = Counter()
    refs = pa.array(sorted(chosen), type=pa.string())
    for batch in data.iter_batches(columns=columns[:7]):
        for i in pc.indices_nonzero(pc.is_in(batch[0], value_set=refs)).to_pylist():
            ref, stamp, value, _, _, buyer, cui = (col[i].as_py() for col in batch.columns)
            occurrences[ref] += 1
            if (not stamp or not value or (stamp[:10], Decimal(value), buyer, cui) != chosen[ref][1:]):
                conflicts.add(ref)
    if not chosen or len(chosen) == len(conflicts):
        raise ValueError("No unambiguous A4 candidates")
    return ({ref: chosen[ref] for ref in sorted(chosen.keys() - conflicts)},
            {"resource": resource, "quarter": quarter, "raw_rows": offset-1, "repeated_DAs": sum(n > 1 for n in occurrences.values()),
             "conflicts_excluded": len(conflicts)})


def as_card(ref, observation, resource):
    row, _, value, buyer, cui = observation
    return dict(procurement_reference=ref, authority_name=buyer, authority_id=cui,
                amount_total=str(value), currency="RON",
                evidence=[dict(
                    id=ref+".export", kind="seap_export", fields=["amount_total", "currency"],
                    resource_id=resource, source_sheet="Sheet1", source_row_number=row, url=URL+resource)])


def correct(result, expected, resource, missing=False):
    if result.status != ("insufficient_evidence" if missing else "ok"):
        return False
    if missing and (result.highlights or not result.explanation):
        return False
    if not missing and result.highlights != result.facts:
        return False
    if not all(len(items) == len(expected) for items in (result.rows, result.evidence, result.facts)):
        return False
    rows = {r.procurement_reference: r for r in result.rows}
    sources = {e.id: e for e in result.evidence}
    facts = {f.id: f for f in result.facts}
    for ref, (number, _, amount, _, _) in expected.items():
        row, source, fact = rows.get(ref), sources.get(ref+".export"), facts.get(ref+".amount_total")
        if not row or not source or not fact:
            return False
        if not (row.currency == "RON" and row.amount_total == amount and row.quantity is None
                and row.sale_unit_price is None and row.catalog_unit_price is None
                and source.url == URL+resource and source.resource_id == resource and source.source_sheet == "Sheet1"
                and source.source_row_number == number and fact.evidence_ids == (source.id,)
                and fact.text.endswith(" " + format(amount, "f").replace(".", ",") + " RON.")):
            return False
    return True


def ods_pairs(workbook, wanted):
    """Stream Sheet1 and check only the indicated DA and total cells."""
    from xml.etree import ElementTree as ET
    from zipfile import ZipFile

    table = "{urn:oasis:names:tc:opendocument:xmlns:table:1.0}"
    value = "{urn:oasis:names:tc:opendocument:xmlns:office:1.0}value"
    index, pairs = 0, {}
    sheet = None
    with ZipFile(workbook) as archive, archive.open("content.xml") as source:
        for event, elem in ET.iterparse(source, events=("start", "end")):
            if event == "start":
                if elem.tag == table + "table" and elem.get(table + "name") == "Sheet1":
                    sheet = elem
                continue
            if elem is sheet:
                break
            if elem.tag != table + "table-row":
                continue
            if sheet is not None:
                repeat = int(elem.get(table + "number-rows-repeated", "1"))
                for row in range(index + 1, index + repeat + 1):
                    if row in wanted:
                        pairs[row] = ods_pair(elem, table, value)
                index += repeat
                sheet.clear()
            elem.clear()
    return pairs


def ods_pair(row, table, value):
    """Read columns C and L without expanding repeated empty columns."""
    column, ref = 0, None
    for cell in row:
        if cell.tag not in (table + "table-cell", table + "covered-table-cell"):
            continue
        column += int(cell.get(table + "number-columns-repeated", "1"))
        if column >= 3 and ref is None:
            ref = "".join(cell.itertext()).strip()
        if column >= 12:
            amount = cell.get(value)
            return ref, Decimal(amount) if amount else None
    return None


def xlsx_pairs(workbook, wanted):
    from openpyxl import load_workbook
    book = load_workbook(workbook, read_only=True, data_only=True)
    pairs = {}
    try:
        # Both published workbooks store the DA in C and total in L.
        for index, row in enumerate(book["Sheet1"].iter_rows(max_col=12, values_only=True), start=1):
            if index in wanted:
                pairs[index] = (row[2], Decimal(str(row[11])) if row[11] is not None else None)
    finally:
        book.close()
    return pairs


def match_counts(wanted, actual):
    """Report source precision separately. Never let a wrong DA pass by rounding."""
    exact = rounded = 0
    largest_delta = Decimal(0)
    ban = Decimal("0.01")
    for row, (ref, amount) in wanted.items():
        observed_ref, value = actual.get(row) or (None, None)
        if observed_ref != ref or value is None:
            continue
        exact += value == amount
        rounded += value.quantize(ban, ROUND_HALF_UP) == amount.quantize(ban, ROUND_HALF_UP)
        largest_delta = max(largest_delta, abs(value - amount))
    return exact, rounded, str(largest_delta)


def check(path, workbook=None):
    sample, report = read_export(path)
    resource = report["resource"]
    buyers = defaultdict(dict)
    for ref, observation in sample.items():
        buyers[observation[3]][ref] = observation
    cards = [as_card(ref, record, resource) for ref, record in sample.items()]
    report.update(distinct_DAs=len(sample), distinct_CUIs=len({s[4] for s in sample.values()}),
                  distinct_names=len(buyers), sample_sha256=hashlib.sha256(
                      json.dumps(sample, sort_keys=True, default=str).encode()).hexdigest())
    for label, inputs in (("ascending", cards), ("descending", cards[::-1])):
        totals = Counter()
        for ref, record in sample.items():
            for kind, q in (("total", f"Care este valoarea totală pentru {ref}?"),
                            ("missing_price", f"Cât a costat un top în {ref}?")):
                if correct(answer_question(q, inputs), {ref: record}, resource, kind == "missing_price"):
                    totals[kind] += 1
        for buyer, expected in buyers.items():
            if correct(answer_question(f"Care este totalul pentru {buyer}?", inputs), expected, resource):
                totals["buyer"] += 1
        report[label] = dict(totals)
    if workbook:
        wanted = {row + 1: (ref, amount) for ref, (row, _, amount, _, _) in sample.items()}
        extension = workbook.suffix.lower().lstrip(".")
        read_pairs = {"ods": ods_pairs, "xlsx": xlsx_pairs}[extension]
        exact, rounded, delta = match_counts(wanted, read_pairs(workbook, wanted))
        report[extension + "_matches"] = exact
        report["matches_to_ban"] = rounded
        report["max_difference_ron"] = delta
    print(json.dumps(report, indent=2))
    target = {"total": len(sample), "missing_price": len(sample), "buyer": len(buyers)}
    return (report["ascending"] == report["descending"] == target
            and (not workbook or report["matches_to_ban"] == len(sample)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("parquet", type=Path)
    parser.add_argument("--workbook", "--xlsx", type=Path)
    args = parser.parse_args()
    raise SystemExit(0 if check(args.parquet, args.workbook) else 1)
