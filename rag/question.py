"""Recognize the question types supported by the A4 answer module."""

from dataclasses import dataclass
import re
from typing import Literal, get_args
import unicodedata


Intent = Literal[
    "auto", "lookup", "unit_price", "catalog_price", "total", "explain_total", "quantity",
    "compare", "quantity_ratio", "quantity_difference",
]
INTENTS = get_args(Intent)


@dataclass(frozen=True)
class Question:
    references: tuple[str, ...]
    intent: Intent
    issue: tuple[Literal["insufficient_evidence", "needs_clarification"], str] | None = None
    paper_spec: tuple[str | None, int | None, int | None] = (None, None, None)
    highest: bool = False
    explain_totals: bool = False


# Remove the sheet count from intent detection so "coli pe top" is not a unit price.
PACK = re.compile(
    r"\b([0-9]+)\s*(?:de\s+)?(?:coli|foi)\b"
    r"(?:\s*(?:/|pe\s+|per\s+)\s*top\b)?"
)
HIGH = re.compile(r"\b(?:mai (?:mult|scump|mar|ridicat)\w*|maxim\w*)\b")
LOW = re.compile(r"\b(?:mai (?:putin|ieftin|mic|scazut)\w*|minim\w*)\b")


def interpret(question: str, intent: Intent) -> Question:
    references = tuple(dict.fromkeys(
        "DA" + digits for digits in re.findall(r"\bDA[\s-]*([0-9]+)\b", question.upper())
    ))
    normalized = unicodedata.normalize("NFD", question.lower())
    words = "".join(char for char in normalized if not unicodedata.combining(char))
    if re.search(r"\b(?:tva|taxa pe valoarea adaugata)\b", words):
        return Question(
            references,
            intent,
            ("insufficient_evidence", "Fișele pilotului nu confirmă regimul TVA al prețurilor afișate."),
        )
    request = re.sub(r"^\s*ignora\s+[^.!?]+[.!?]\s*", "", words)
    request = re.split(r"[,;]\s*(?:nu|chiar daca)\b", request, maxsplit=1)[0]
    if re.search(r"\b(?:eur|euro|usd|dolari|gbp|lire sterline)\b|[€$£]", request):
        return Question(references, intent, (
            "needs_clarification", "Pilotul compară valori în RON. Dorești sumele publicate în lei?"
        ))
    if re.search(r"(?:\b(?:pe|per|o|un)\s+|/\s*)(?:coala|foaie|bax|cutie|kg|palet)\b", request):
        return Question(references, intent, (
            "needs_clarification", "Unitatea de preț din pilot este topul. Dorești prețul pe top?"
        ))
    formats = set(re.findall(r"\ba[0-6]\b", request))
    weights = set(re.findall(r"\b([0-9]+)\s*(?:g|gr|gsm)(?:\s*/\s*m(?:2|²|p))?\b", request))
    packs = set(PACK.findall(request))
    if any(len(values) > 1 for values in (formats, weights, packs)):
        return Question(references, intent, (
            "needs_clarification", "Alege un singur format, gramaj și număr de coli pe top."
        ))
    paper_spec = (
        next(iter(formats)).upper() if formats else None,
        int(next(iter(weights))) if weights else None,
        int(next(iter(packs))) if packs else None,
    )
    if intent == "auto":
        inferred = _infer_intent(PACK.sub(" ", request))
        if inferred is None:
            return Question(references, "auto", (
                "needs_clarification", "Precizează ce dorești să afli despre achiziție. Poți cere prețul pe top, "
                "cantitatea, valoarea totală sau prețul de catalog."
            ))
        intent = inferred
    return Question(
        references, intent, paper_spec=paper_spec,
        highest=bool(HIGH.search(request)),
        explain_totals=bool(re.search(r"\b(?:explic\w*|de ce)\b.*\btotal\w*", request)),
    )


def _infer_intent(request: str) -> Intent | None:
    unit = re.search(
        r"\b(?:pe top|per top|ron/top|lei/top|unui top|un top|fiecare top|topul(?:ui)?|"
        r"unitar\w*|pe unitate|pret\w* (?:de |la )?vanzare)\b", request
    )
    total = re.search(r"\b(?:total\w*|suma|valoarea achizitiei)\b", request)
    catalog = re.search(r"\bcatalog\w*\b", request)
    quantity = re.search(r"\b(?:cantitat\w*|cate topuri|numar\w* de topuri)\b", request)
    calculation = re.search(r"\b(?:calcul\w*|ecuat\w*|inmult\w*)\b", request)
    if calculation and (total or (unit and quantity)):
        return "explain_total"
    if re.search(r"\b(?:de cate ori|raportul|raport)\b.*\b(?:topuri\w*|cantitat\w*)\b", request):
        return "quantity_ratio"
    if re.search(r"\bcu cate topuri\b", request) or (
        quantity and re.search(r"\b(?:difer\w*|compar\w*)\b", request)
    ):
        return "quantity_difference"
    if quantity and not (catalog or total or unit):
        return "quantity"
    high, low = HIGH.search(request), LOW.search(request)
    if high or low or re.search(r"\b(?:compar\w*|difer\w*|economis\w*|cu cat|cel mai)\b", request):
        if (high and low) or catalog:
            return None
        return "compare" if unit or re.search(r"\btop\b", request) else None
    if catalog:
        return "catalog_price"
    if unit and not (quantity or total):
        return "unit_price"
    if total and not unit:
        return "total"
    if re.fullmatch(r"\s*(?:caut\s+)?da[\s-]*[0-9]+[.?! ]*", request) or re.search(
        r"\b(?:datele|detalii\w*|informatii\w*|rezumat\w*|arata fisa)\b", request
    ):
        return "lookup"
    return None
