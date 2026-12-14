"""Download and validate official annual BNR XML archives, retaining provenance."""

from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import subprocess
import xml.etree.ElementTree as ET
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def parse_archive(path):
    root = ET.parse(path).getroot()
    namespace = root.tag.split("}")[0][1:] if root.tag.startswith("{") else ""
    if namespace not in (
        "http://www.bnr.ro/xsd",
        "https://www.bnr.ro/xsd",
        "https://curs.bnr.ro/xsd",
    ):
        raise ValueError("Unexpected BNR XML namespace")
    ns = {"b": namespace}
    base = root.find(".//b:OrigCurrency", ns)
    if base is None or base.text != "RON":
        raise ValueError("Unexpected BNR base currency")
    rows = []
    for cube in root.findall(".//b:Cube", ns):
        day = date.fromisoformat(cube.attrib["date"])
        if day < date(2005, 7, 1):
            continue
        for rate in cube:
            currency = rate.attrib["currency"]
            if rate.text is None or rate.text.strip() in ("", "-"):
                continue
            value = Decimal(rate.text)
            units = int(rate.attrib.get("multiplier", "1"))
            if not value.is_finite() or value <= 0 or units <= 0:
                raise ValueError("Invalid rate")
            rows.append(
                {
                    "rate_id": f"BNR:{day}:{currency}",
                    "currency": currency,
                    "rate_date": day.isoformat(),
                    "rate_value": str(value),
                    "unit_multiplier": units,
                }
            )
    if not rows:
        raise ValueError("No supported BNR rates")
    return rows


def fetch(year, directory):
    url = f"https://curs.bnr.ro/files/xml/years/nbrfxrates{year}.xml"
    path = directory / f"nbrfxrates{year}.xml"
    if not path.exists():
        tmp = path.with_suffix(".download")
        try:
            subprocess.run(
                [
                    "curl",
                    "--fail",
                    "--location",
                    "--silent",
                    "--show-error",
                    "--retry",
                    "2",
                    "--max-time",
                    "60",
                    url,
                    "--output",
                    str(tmp),
                ],
                check=True,
                capture_output=True,
            )
            parse_archive(tmp)
            tmp.replace(path)
        finally:
            if tmp.exists():
                tmp.unlink()
    rows = parse_archive(path)
    if any(int(r["rate_date"][:4]) != year for r in rows):
        raise ValueError("Wrong archive year")
    return {
        "year": year,
        "url": url,
        "path": str(path.relative_to(ROOT)),
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "quotes": len(rows),
        "unavailable_quotes": sum(
            1
            for e in ET.parse(path).getroot().iter()
            if e.tag.endswith("Rate") and (e.text is None or e.text.strip() in ("", "-"))
        ),
        "first_date": min(r["rate_date"] for r in rows),
        "last_date": max(r["rate_date"] for r in rows),
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--start-year", type=int, default=2005)
    p.add_argument("--end-year", type=int, default=2026)
    a = p.parse_args()
    if not 2005 <= a.start_year <= a.end_year:
        p.error("Choose an ordered range starting in 2005 or later")
    directory = ROOT / "data/raw/bnr"
    directory.mkdir(parents=True, exist_ok=True)
    result = []
    errors = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        pending = {pool.submit(fetch, y, directory): y for y in range(a.start_year, a.end_year + 1)}
        for future in concurrent.futures.as_completed(pending):
            try:
                item = future.result()
                result.append(item)
                print(f"BNR {item['year']}: {item['quotes']} quotes", flush=True)
            except (
                OSError,
                ValueError,
                KeyError,
                ET.ParseError,
                InvalidOperation,
                subprocess.CalledProcessError,
            ) as ex:
                errors.append({"year": pending[future], "error": str(ex)})
                print(f"FAILED BNR {pending[future]}: {ex}", flush=True)
    (directory / "manifest.json").write_text(
        json.dumps(
            {"archives": sorted(result, key=lambda x: x["year"]), "errors": errors},
            ensure_ascii=False,
            indent=2,
        )
    )
    if errors:
        raise SystemExit("Some BNR archives unavailable; see local manifest")


if __name__ == "__main__":
    main()
