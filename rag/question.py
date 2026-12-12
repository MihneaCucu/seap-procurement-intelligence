"""Recognize the question types supported by the A4 answer module."""

from dataclasses import dataclass
import re
from typing import Literal, get_args
import unicodedata


Intent = Literal[
    "auto", "lookup", "unit_price", "catalog_price", "total", "explain_total", "quantity", "compare", "quantity_ratio"
]
INTENTS = get_args(Intent)


@dataclass(frozen=True)
class Question:
    references: tuple[str, ...]
    intent: Intent
    issue: tuple[Literal["insufficient_evidence", "needs_clarification"], str] | None = None
    paper_spec: tuple[str | None, int | None, int | None] = (None, None, None)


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
    format_match = re.search(r"\ba[0-6]\b", request)
    weight_match = re.search(r"\b([0-9]+)\s*(?:g|gr|gsm)(?:\s*/\s*m(?:2|²|p))?\b", request)
    pack_match = re.search(r"\b([0-9]+)\s*(?:de\s+)?(?:coli|foi)\s*(?:/|pe\s+|per\s+)\s*top\b", request)
    paper_spec = (
        format_match[0].upper() if format_match else None,
        int(weight_match[1]) if weight_match else None,
        int(pack_match[1]) if pack_match else None,
    )
    if intent == "auto":
        inferred = _infer_intent(request)
        if inferred is None:
            return Question(references, "auto", (
                "needs_clarification", "Pentru comparația A4, precizează dacă vrei prețul de vânzare pe top."
            ))
        intent = inferred
    return Question(references, intent, paper_spec=paper_spec)


def _infer_intent(request: str) -> Intent | None:
    unit = re.search(r"\b(?:pe top|per top|ron/top|lei/top|unui top|un top|fiecare top|unitar\w*|pe unitate)\b", request)
    total = re.search(r"\b(?:total\w*|suma|valoarea achizitiei)\b", request)
    catalog = re.search(r"\b(?:catalog\w*)\b", request)
    quantity = re.search(r"\b(?:cantitat\w*|cate topuri|numar\w* de topuri)\b", request)
    calculation = re.search(r"\b(?:calcul\w*|ecuat\w*|inmult\w*)\b", request)
    if calculation and (total or (unit and quantity)):
        return "explain_total"
    if re.search(r"\b(?:de cate ori|raportul|raport)\b.*\b(?:topuri\w*|cantitat\w*)\b", request):
        return "quantity_ratio"
    comparison = re.search(
        r"\b(?:compar\w*|difer\w*|economis\w*|cu cat|cel mai|"
        r"mai (?:putin\w*|mult\w*|ieftin\w*|scump\w*|mic\w*|mar\w*|scazut\w*))\b",
        request,
    )
    if comparison:
        return "compare" if unit and not catalog else None
    if catalog:
        return "catalog_price"
    if unit:
        return "unit_price"
    if total:
        return "total"
    if quantity:
        return "quantity"
    return "lookup"
