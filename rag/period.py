"""Award-date filters supported by the A4 pilot."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
import re

from .provenance import PILOT


YEAR = re.compile(r"\b(?:19|20)\d{2}\b(?!\s*(?:de )?(?:topuri|coli|foi|file|g|gr|gsm|grame)\b)")
QUARTER = re.compile(r"\b(?:[tq](?=\s*\d)|trim\.?|trimestrul)\s*(?:al )?(iv|iii|ii|i|[1-4])(?:-lea)?\b")
UNSUPPORTED = re.compile(
    r"\b(?:ianuarie|februarie|martie|aprilie|mai(?= \d{4})|iunie|iulie|august|septembrie|octombrie|"
    r"noiembrie|decembrie|luna|semestr\w*|anul (?:trecut|acesta|curent|viitor|anterior|precedent|urmator)|"
    r"trimestr\w*|[tq]\s*\d+)\b"
    r"|\b(?:inainte de|dupa|pana in|pana la|incepand(?: cu| din)?|anterio\w*|ulterio\w*|intre|de la)\s+(?:anul )?\d{4}\b"
    r"|\b\d{1,4}[./\-–]\d{1,4}\b"
)


@dataclass(frozen=True)
class AwardPeriod:
    year: int
    quarter: int | None

    def includes(self, record: Mapping) -> bool | None:
        value = record.get("transaction_date")
        if record.get("date_basis") != "award_date" or not isinstance(value, str):
            return None
        # Check both inclusion and exclusion against the reviewed export before filtering.
        pilot = PILOT.get(record.get("procurement_reference"))
        if pilot is not None and value != pilot["seap_export"]["award_date"]:
            return None
        try:
            awarded = date.fromisoformat(value)
        except ValueError:
            return None
        return awarded.year == self.year and (self.quarter is None or (awarded.month - 1) // 3 + 1 == self.quarter)


def award_period(text: str) -> AwardPeriod | None:
    """Parse one calendar year, optionally narrowed to a quarter. Reject ambiguous periods."""
    years = YEAR.findall(text)
    quarters = QUARTER.findall(text)
    remaining = QUARTER.sub(" ", text)
    if (years or quarters) and re.search(
        r"\b(?:finalizat\w*|finalizari\w*|publicari\w*|publicat(?:e|a)? (?:in|din)|"
        r"incheiat\w*|semnat\w*|data (?:platii|contractului))\b", text
    ):
        raise ValueError("Pot filtra perioada doar după data atribuirii, nu după publicare sau finalizare.")
    if UNSUPPORTED.search(remaining):
        raise ValueError("Precizează anul atribuirii și, opțional, trimestrul.")
    if not years and not quarters:
        return None
    if len(years) != 1 or len(quarters) > 1:
        raise ValueError("Precizează un singur an de atribuire, opțional cu trimestrul, de exemplu T3 2026.")
    quarter = None
    if quarters:
        token = quarters[0]
        quarter = int(token) if token.isdigit() else ("i", "ii", "iii", "iv").index(token) + 1
    return AwardPeriod(int(years[0]), quarter)
