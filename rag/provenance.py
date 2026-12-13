"""Offline cross-checks for the reviewed A4 pilot and unique source locations."""

from collections.abc import Mapping
from decimal import Decimal
import json
from pathlib import Path
import re
from urllib.parse import urlsplit


# Reviewed source observations are separate from the cards passed by retrieval.
# They are checks only. Missing card fields must never be filled from this file.
PILOT = json.loads(Path(__file__).with_name("pilot_sources.json").read_text(encoding="utf-8"))
NUMERIC = {"amount_total", "quantity", "sale_unit_price", "catalog_unit_price"}
SPEC = {"unit", "currency", "paper_size", "grammage_gsm", "sheets_per_ream"}


def _page(source: Mapping) -> tuple[str, str]:
    url = source.get("url")
    if not isinstance(url, str):
        raise ValueError("Lipsește URL-ul dovezii.")
    parsed = urlsplit(url)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
            or any(c.isspace() for c in url)):
        raise ValueError("Sursa trebuie să aibă un URL HTTPS.")
    host = parsed.hostname.lower()
    if parsed.port not in (443, None):
        host += f":{parsed.port}"
    path = parsed.path.rstrip("/")
    # CKAN links may use a dataset slug or UUID for the same resource,
    # including a /download/file suffix. Identify the resource itself.
    if host == "data.gov.ro" and (m := re.search(r"/resource/([^/]+)(?:/|$)", path)):
        path = "/resource/" + m[1].lower()
    return host, path


# Determine the type of a reviewed URL independently of the card's label.
PAGE_KINDS = {
    _page(source): kind for sources in PILOT.values() for kind, source in sources.items()
}


def location(source: Mapping) -> tuple | None:
    page = _page(source)
    kind = PAGE_KINDS.get(page, source.get("kind"))
    if kind == "sicap_page":
        return ("sicap", *page)
    if kind == "seap_export":
        if source.get("kind") != kind:
            return None
        sheet, row = source.get("source_sheet"), source.get("source_row_number")
        if not isinstance(sheet, str) or not sheet or type(row) is not int or row <= 0:
            raise ValueError("Exportul trebuie să indice foaia și numărul rândului.")
        return ("export", *page, sheet, row)
    return None


PILOT_OWNERS = {
    location({"kind": kind, **source}): ref
    for ref, sources in PILOT.items()
    for kind, source in sources.items()
}


def conflicting_locations(records) -> set[tuple]:
    owners = {}
    conflicts = set()
    for record in records:
        sources = record.get("evidence", ())
        if not isinstance(sources, (list, tuple)):
            raise ValueError("Dovezile trebuie să fie o listă.")
        for source in sources:
            if not isinstance(source, Mapping):
                raise ValueError("Fiecare dovadă trebuie să fie un obiect JSON.")
            ref = record.get("procurement_reference")
            source_id = source.get("id")
            if not isinstance(source_id, str) or not source_id.strip():
                raise ValueError(f"{ref}: dovada trebuie să aibă un ID.")
            # Opaque IDs are also used as keys in the rendered answer. A
            # second owner must not be hidden by a later buyer/DA filter.
            for key in (location(source), ("id", source_id)):
                if key is not None and owners.setdefault(key, ref) != ref:
                    conflicts.add(key)
    return conflicts


def mismatch(record: Mapping, source: Mapping) -> str | None:
    """Check a known pilot location and each attributed observation, including its units."""
    ref = record["procurement_reference"]
    kind = source.get("kind")
    page = _page(source)
    if kind not in ("seap_export", "sicap_page") or PAGE_KINDS.get(page, kind) != kind:
        return "location"
    if page[0] == "data.gov.ro" and page[1].startswith("/resource/"):
        resource = source.get("resource_id")
        if kind != "seap_export" or (resource is not None and str(resource).lower() != page[1].split("/")[-1]):
            return "location"
    if ref not in PILOT:
        return "location" if location(source) in PILOT_OWNERS else None
    expected = PILOT[ref].get(kind)
    if not expected or any(source.get(k) != expected.get(k) for k in (
        "url", "source_sheet", "source_row_number", "resource_id"
    )):
        return "location"
    if source.get("excerpt") is not None and source["excerpt"] != expected["excerpt"]:
        return "excerpt"
    for field in source["fields"]:
        if field not in expected["values"]:
            return "fields"
        actual = record.get(field)
        if actual is None:
            continue
        target = expected["values"][field]
        if field in NUMERIC:
            if not isinstance(actual, str):
                raise ValueError(f"{ref}: {field} trebuie să fie un șir zecimal.")
            try:
                if Decimal(actual) == Decimal(target):
                    continue
            except ArithmeticError as exc:
                raise ValueError(f"{ref}: valoare zecimală invalidă.") from exc
        if actual != target:
            return field
    return None
