"""Build the A4 corpus: one card per DA, joining the SEAP export row with its SICAP page.

The export gives the total, currency, buyer, CPV and date. The SICAP page gives the
quantity, unit, unit prices and paper specification. Every value on a card is backed by
an evidence entry that names it in ``fields``. Missing values stay ``None``.

Repeated DA references are reported in the manifest, never merged or repaired:
an exact duplicate is a repetition, a different total is a conflict.
"""

from __future__ import annotations

import argparse
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import re
import sys

from .provenance import mismatch


SICAP_FILE = "sicap_a4_pilot.parquet"
ELIGIBLE_FILE = "procurement_analysis_2007_2026_pilot.parquet"
ALL_FILE = "procurement_records_2007_2026_pilot_all.parquet"
REVIEWED_SOURCES = Path(__file__).with_name("pilot_sources.json")

# Same field order as the reviewed fixtures in rag/tests/a4_pilot.jsonl.
EXPORT_FIELDS = ("amount_total", "currency")
SICAP_FIELDS = ("currency", "quantity", "unit", "sale_unit_price",
                "paper_size", "grammage_gsm", "sheets_per_ream", "catalog_unit_price")
PLURAL = {"top": "topuri"}


# ---------------------------------------------------------------- formatting

def decimal_text(value: Decimal | None, min_digits: int = 0) -> str | None:
    """Decimal -> string without float conversion: 23900.000000 -> '23900', 12.2 -> '12.20' (min_digits=2)."""
    if value is None:
        return None
    integer, _, fraction = format(value, "f").partition(".")
    fraction = fraction.rstrip("0").ljust(min_digits, "0")
    return integer + ("." + fraction if fraction else "")


def money_text(value: Decimal | None) -> str | None:
    """Totals keep no decimals when whole ('305'), otherwise at least two ('800.50')."""
    text = decimal_text(value)
    if text is None or "." not in text:
        return text
    return decimal_text(value, 2)


# ---------------------------------------------------------------- SICAP text

def parse_spec(description: str | None) -> dict:
    """Read format, grammage and sheets per ream from a SICAP product description."""
    text = description or ""
    size = re.search(r"\bA([0-6])\b", text)
    grammage = re.search(r"\b(\d{2,3})\s*(?:g|gr)\b\s*(?:/\s*m(?:²|2|p)\b)?", text, re.IGNORECASE)
    sheets = re.search(r"\b(\d+)\s*coli\s*/\s*top\b", text, re.IGNORECASE)
    return {
        "paper_size": f"A{size[1]}" if size else None,
        "grammage_gsm": int(grammage[1]) if grammage else None,
        "sheets_per_ream": int(sheets[1]) if sheets else None,
    }


def export_excerpt(row: Mapping) -> str:
    period = f"{str(row['source_period']).upper()} {row['source_year']}"
    return (f"{row['source_sheet']}, rândul {row['source_row_number']}, achiziția "
            f"{row['procurement_reference']}. Exportul {period} indică "
            f"{decimal_text(row['amount_decimal'], 2)} {row['currency_source']}.")


def sicap_excerpt(sicap: Mapping) -> str:
    unit = sicap["quantity_unit"]
    quantity = sicap["quantity_offered"]
    unit_word = unit if quantity == 1 else PLURAL.get(unit, unit)
    parts = [f"{sicap['product_description']}."]
    if quantity is not None:
        parts.append(f"Cantitate oferită {decimal_text(quantity)} {unit_word}.")
    if sicap["sale_unit_price_ron"] is not None:
        parts.append(f"Preț de vânzare {decimal_text(sicap['sale_unit_price_ron'], 2)} RON/{unit}.")
    if sicap["catalog_unit_price_ron"] is not None:
        parts.append(f"Preț de catalog {decimal_text(sicap['catalog_unit_price_ron'], 2)} RON/{unit}.")
    return " ".join(parts)


# ---------------------------------------------------------------- repetitions

def choose_row(ref: str, rows: Sequence[Mapping], eligible_ids: set[str],
               sicap: Mapping | None) -> tuple[Mapping | None, list[dict], list[str]]:
    """Pick the export row for a DA and describe every other occurrence.

    Returns (chosen row or None, occurrences for the manifest, conflicts).
    """
    conflicts: list[str] = []
    eligible = [r for r in rows if r["record_id"] in eligible_ids]
    chosen = None
    if sicap is not None:
        chosen = next((r for r in rows if r["record_id"] == sicap["record_id"]), None)
        if chosen is None:
            conflicts.append(f"{ref}: rândul legat de SICAP ({sicap['record_id']}) lipsește din export.")
        elif chosen["record_id"] not in eligible_ids:
            conflicts.append(f"{ref}: rândul legat de SICAP nu este eligibil.")
    elif len(eligible) == 1:
        chosen = eligible[0]
    elif not eligible:
        conflicts.append(f"{ref}: nicio apariție eligibilă.")
    else:
        conflicts.append(f"{ref}: {len(eligible)} apariții eligibile fără legătură SICAP; nu aleg una.")

    occurrences = []
    for row in sorted(rows, key=lambda r: r["source_row_number"]):
        # Amount and currency first: a row flagged as an exact duplicate must still carry the same total.
        if chosen is not None and row["record_id"] == chosen["record_id"]:
            role = "selected"
        elif chosen is not None and (row["amount_decimal"], row["currency_source"]) != (
                chosen["amount_decimal"], chosen["currency_source"]):
            role = "different_total"
            flagged = " deși e marcat duplicat exact" if row["exact_duplicate_of"] == chosen["record_id"] else ""
            conflicts.append(f"{ref}: rândul {row['source_row_number']} are alt total{flagged} "
                             f"({decimal_text(row['amount_decimal'])} {row['currency_source']}).")
        elif chosen is not None and row["exact_duplicate_of"] == chosen["record_id"]:
            role = "exact_duplicate"
        else:
            role = "repetition"
        occurrences.append({
            "record_id": row["record_id"],
            "source_resource_id": row["source_resource_id"],
            "source_sheet": row["source_sheet"],
            "source_row_number": row["source_row_number"],
            "eligible": row["record_id"] in eligible_ids,
            "exact_duplicate_of": row["exact_duplicate_of"],
            "amount_total": money_text(row["amount_decimal"]),
            "currency": row["currency_source"],
            "role": role,
        })
    return chosen, occurrences, conflicts


def sicap_conflicts(ref: str, row: Mapping, sicap: Mapping) -> list[str]:
    """Quantity x price must equal the SICAP total, which must equal the export total.

    When the SICAP total is missing, quantity x price is compared with the export total directly.
    """
    found = []
    q, price, total = sicap["quantity_offered"], sicap["sale_unit_price_ron"], sicap["sale_total_ron"]
    export = f"{decimal_text(row['amount_decimal'])} {row['currency_source']}"
    if None not in (q, price, total) and q * price != total:
        found.append(f"{ref}: SICAP {decimal_text(q)} × {decimal_text(price)} ≠ {decimal_text(total)}.")
    if total is not None:
        if row["currency_source"] != "RON" or total != row["amount_decimal"]:
            found.append(f"{ref}: totalul SICAP {decimal_text(total)} RON diferă de export ({export}).")
    elif None not in (q, price) and (row["currency_source"] != "RON" or q * price != row["amount_decimal"]):
        found.append(f"{ref}: SICAP {decimal_text(q)} × {decimal_text(price)} RON (fără total SICAP) "
                     f"diferă de export ({export}).")
    return found


# ---------------------------------------------------------------- cards

def make_card(row: Mapping, sicap: Mapping | None, export_url: str, reviewed: Mapping) -> dict:
    """One card from the chosen export row and, when there is one, its SICAP page."""
    ref = row["procurement_reference"]
    known = reviewed.get(ref, {})
    card = {
        "record_id": row["record_id"],
        "procurement_reference": ref,
        "authority_name": row["authority_name"],
        "authority_id": row["authority_id"],
        "cpv_code": row["cpv_code"],
        "title": row["title"],
        "paper_size": None, "grammage_gsm": None, "sheets_per_ream": None,
        "amount_total": money_text(row["amount_decimal"]),
        "currency": row["currency_source"],
        "quantity": None, "unit": None, "sale_unit_price": None, "catalog_unit_price": None,
        "evidence": [],
        "transaction_date": row["transaction_date"].isoformat() if row["transaction_date"] else None,
        "date_basis": row["date_basis"],
    }
    card["evidence"].append({
        "id": f"{ref}.export",
        "kind": "seap_export",
        "resource_id": row["source_resource_id"],
        "url": export_url,
        "fields": [f for f in EXPORT_FIELDS if card[f] is not None],
        # The three pilot DAs keep their reviewed wording verbatim (rag/provenance.py checks it).
        "excerpt": known.get("seap_export", {}).get("excerpt") or export_excerpt(row),
        "source_sheet": row["source_sheet"],
        "source_row_number": row["source_row_number"],
        "procurement_reference": ref,
    })
    if sicap is not None:
        card.update(parse_spec(sicap["product_description"]))
        card.update({
            "quantity": decimal_text(sicap["quantity_offered"]),
            "unit": sicap["quantity_unit"],
            "sale_unit_price": decimal_text(sicap["sale_unit_price_ron"], 2),
            "catalog_unit_price": decimal_text(sicap["catalog_unit_price_ron"], 2),
        })
        card["evidence"].append({
            "id": f"{ref}.sicap",
            "kind": "sicap_page",
            "url": sicap["source_url"],
            "fields": [f for f in SICAP_FIELDS if card[f] is not None],
            "excerpt": known.get("sicap_page", {}).get("excerpt") or sicap_excerpt(sicap),
            "procurement_reference": ref,
        })
    return card


def build_corpus(all_rows: Iterable[Mapping], eligible_ids: set[str], sicap_rows: Iterable[Mapping],
                 export_urls: Mapping[str, str], reviewed: Mapping,
                 kept_cards: Sequence[Mapping] = ()) -> tuple[list[dict], dict]:
    """Pure core: rows in, (cards, per-DA report) out. No file access."""
    by_ref: dict[str, list[Mapping]] = defaultdict(list)
    for row in all_rows:
        by_ref[row["procurement_reference"]].append(row)
    sicap_by_ref: dict[str, Mapping] = {}
    for sicap in sicap_rows:
        if sicap["procurement_reference"] in sicap_by_ref:
            raise ValueError(f"{sicap['procurement_reference']}: mai multe pagini SICAP pentru același DA.")
        sicap_by_ref[sicap["procurement_reference"]] = sicap

    cards, report = [], {}
    for ref in sorted(set(by_ref) | set(sicap_by_ref)):
        sicap = sicap_by_ref.get(ref)
        chosen, occurrences, conflicts = choose_row(ref, by_ref.get(ref, []), eligible_ids, sicap)
        if chosen is not None and sicap is not None:
            conflicts += sicap_conflicts(ref, chosen, sicap)
        if chosen is not None:
            url = export_urls.get(chosen["source_resource_id"])
            if url is None:
                raise ValueError(f"{ref}: nu știu URL-ul resursei {chosen['source_resource_id']}.")
            card = make_card(chosen, sicap, url, reviewed)
            # Same check the answer layer applies: a reviewed excerpt must still match the card's values.
            for source in card["evidence"]:
                if problem := mismatch(card, source):
                    conflicts.append(f"{ref}: dovada {source['id']} nu se potrivește cu sursa revizuită ({problem}).")
            cards.append(card)
        report[ref] = {
            "origin": "data",
            "card": chosen is not None,
            "sicap": sicap is not None,
            "occurrences": occurrences,
            "conflicts": conflicts,
        }

    for card in kept_cards:  # temporary: reviewed cards whose rows are not in the data yet
        ref = card["procurement_reference"]
        if ref in report:
            continue
        cards.append(dict(card))
        report[ref] = {"origin": "copied", "card": True, "sicap": False, "occurrences": [], "conflicts": []}

    cards.sort(key=lambda c: c["procurement_reference"])
    return cards, report


# ---------------------------------------------------------------- files

def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_inputs(data_dir: Path) -> dict:
    """Read the private extract (Parquet + manifest.json) and check it against its manifest."""
    try:
        import duckdb  # only needed here; the pure functions above work without it
    except ImportError as exc:
        raise SystemExit("Lipsește duckdb: pip install -r dataset/requirements.txt") from exc

    manifest = json.loads((data_dir / "manifest.json").read_text(encoding="utf-8"))
    files = {}
    for name in (SICAP_FILE, ELIGIBLE_FILE, ALL_FILE):
        path = data_dir / name
        expected = manifest.get("parquet", {}).get(name, {}).get("sha256")
        digest = _sha256(path)
        if expected and digest != expected:
            raise ValueError(f"{name}: SHA-256 diferit de manifest.")
        files[name] = {"path": path, "sha256": digest}

    db = duckdb.connect()

    def rows(name: str) -> list[dict]:
        rel = db.read_parquet(str(files[name]["path"]))
        return [dict(zip(rel.columns, values)) for values in rel.fetchall()]

    all_rows, eligible, sicap = rows(ALL_FILE), rows(ELIGIBLE_FILE), rows(SICAP_FILE)
    eligible_ids = {r["record_id"] for r in eligible}
    if not eligible_ids <= {r["record_id"] for r in all_rows}:
        raise ValueError(f"{ELIGIBLE_FILE} conține rânduri care lipsesc din {ALL_FILE}.")
    for name, data in ((ALL_FILE, all_rows), (ELIGIBLE_FILE, eligible), (SICAP_FILE, sicap)):
        files[name]["rows"] = len(data)

    sources = manifest.get("source", [])
    sources = [sources] if isinstance(sources, Mapping) else list(sources)
    export_urls = {s["resource_id"]: f"https://data.gov.ro/dataset/{s['package_id']}/resource/{s['resource_id']}"
                   for s in sources}
    return {"manifest": manifest, "files": files, "all_rows": all_rows,
            "eligible_ids": eligible_ids, "sicap_rows": sicap, "export_urls": export_urls}


def corpus_manifest(cards: Sequence[Mapping], report: Mapping, inputs: Mapping, corpus_bytes: bytes,
                    kept_from: Sequence[str]) -> dict:
    dates = sorted(c["transaction_date"] for c in cards if c.get("transaction_date"))
    sources = inputs["manifest"].get("source", [])
    sources = [sources] if isinstance(sources, Mapping) else list(sources)
    return {
        "corpus": "corpus.jsonl",
        "sha256": hashlib.sha256(corpus_bytes).hexdigest(),
        "version": f"{inputs['manifest'].get('release', 'unknown')}+{hashlib.sha256(corpus_bytes).hexdigest()[:12]}",
        "builder": "rag/corpus.py",
        "period": {"from": dates[0] if dates else None, "to": dates[-1] if dates else None},
        "cards": len(cards),
        "cards_with_unit_price": sum(c.get("sale_unit_price") is not None for c in cards),
        "cards_total_only": sum(c.get("sale_unit_price") is None for c in cards),
        "conflicts": sum(len(r["conflicts"]) for r in report.values()),
        "inputs": {
            "release": inputs["manifest"].get("release"),
            "files": [{"name": n, "sha256": f["sha256"], "rows": f["rows"]} for n, f in inputs["files"].items()],
            "kept_cards": list(kept_from),
        },
        "export_sources": [{
            "resource_id": s.get("resource_id"),
            "name": s.get("name"),
            "sha256_used": s.get("sha256"),
            "note": "Rândurile din dovezi se referă la versiunea cu sha256_used. Portalul poate servi azi "
                    "o versiune revizuită; potrivirea între versiuni se face după DA și sumă.",
            "revision": s.get("revision"),
        } for s in sources],
        "references": report,
    }


def main(argv: Sequence[str] | None = None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # Windows consoles default to cp1252
    parser = argparse.ArgumentParser(description="Construiește corpus.jsonl și manifestul din extrasul privat.")
    parser.add_argument("--data", type=Path, required=True, help="Directorul extras din arhiva seap-build-corpus.")
    parser.add_argument("--out", type=Path, required=True, help="Directorul de ieșire (în afara repo-ului).")
    parser.add_argument("--keep-cards", type=Path, action="append", default=[],
                        help="Fișe revizuite păstrate ca atare dacă DA-ul lipsește din date. Opțiune repetabilă.")
    args = parser.parse_args(argv)
    if args.out.resolve() == args.data.resolve():
        # Both folders hold a manifest.json; writing here would overwrite the extract's own manifest.
        parser.error("--out trebuie să fie alt director decât --data.")

    inputs = load_inputs(args.data)
    reviewed = json.loads(REVIEWED_SOURCES.read_text(encoding="utf-8"))
    kept = [json.loads(line) for path in args.keep_cards
            for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    cards, report = build_corpus(inputs["all_rows"], inputs["eligible_ids"], inputs["sicap_rows"],
                                 inputs["export_urls"], reviewed, kept)

    corpus = "".join(json.dumps(c, ensure_ascii=False) + "\n" for c in cards).encode("utf-8")
    manifest = corpus_manifest(cards, report, inputs, corpus, [p.as_posix() for p in args.keep_cards])
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "corpus.jsonl").write_bytes(corpus)
    (args.out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
                                            encoding="utf-8")

    print(f"{manifest['cards']} fișe ({manifest['cards_with_unit_price']} cu preț unitar, "
          f"{manifest['cards_total_only']} doar cu total) → {args.out / 'corpus.jsonl'}")
    for ref, item in report.items():
        repeats = sum(o["role"] != "selected" for o in item["occurrences"])
        note = "copiată din fișele revizuite" if item["origin"] == "copied" else f"{repeats} repetiții"
        print(f"- {ref}: {note}" + "".join(f"\n  ! {c}" for c in item["conflicts"]))
    return 1 if manifest["conflicts"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
