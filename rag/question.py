"""Recognize the question types supported by the A4 answer module."""

from dataclasses import dataclass
from decimal import Decimal
import re
from typing import Literal, get_args

from .authorities import CONSTANTA, HOSPITAL, mentioned_authorities, normalize


Intent = Literal[
    "auto", "lookup", "unit_price", "catalog_price", "total", "explain_total", "quantity",
    "compare", "quantity_ratio", "quantity_difference", "quantity_sum", "compare_total", "spend_sum",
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
    excluded: tuple[str, ...] = ()
    amount: Decimal | None = None
    authorities: tuple[str, ...] = ()
    both: bool = False

    @property
    def include_export_only(self) -> bool:
        """The default demo compares two complete cards, with a third for targeted queries."""
        return bool(self.references or self.amount is not None or CONSTANTA in self.authorities
                    or self.authorities == (HOSPITAL,))


PACK = re.compile(
    r"\b([0-9]+)\s*(?:de\s+)?(?:coli|foi|file)\b"
    r"(?:\s*(?:/|pe\s+|per\s+)\s*top\b)?"
)
HIGH = re.compile(r"\b(?:mai (?:mult|scump|mare|mari|ridicat)\w*|maxim\w*)\b")
LOW = re.compile(r"\b(?:mai (?:putin|ieftin|mic|scazut)\w*|minim\w*)\b")
REFERENCE = re.compile(r"\bda[\s-]*([0-9]+)\b")
EXCLUDED = re.compile(
    r"\b(?:ignora|exclude|excluzand|fara|nu|cu exceptia)\s+(?:(?:din|pentru|in|achizitia|cea din)\s+)*"
    r"da[\s-]*[0-9]+\b(?:\s*(?:,|si|sau)\s*da[\s-]*[0-9]+\b)*"
)
MONEY = re.compile(
    r"(?<![\w.,])([0-9]{1,3}(?:[. ][0-9]{3})+(?:,[0-9]{1,2})?|[0-9]+(?:[.,][0-9]{1,2})?)"
    r"\s*(?:de\s+)?(?:ron|lei)\b(?!\s*(?:/\s*|(?:pe|per)\s+)(?:un\s+)?top\b)"
)


def _amount(value: str) -> Decimal:
    value = value.replace(" ", "")
    if "," in value or re.search(r"\.[0-9]{3}$", value):
        value = value.replace(".", "").replace(",", ".")
    return Decimal(value)


def _references(words: str) -> tuple[str, ...]:
    return tuple(dict.fromkeys("DA" + number for number in REFERENCE.findall(words)))


def interpret(question: str, intent: Intent) -> Question:
    words = normalize(question)
    excluded = _references(" ".join(EXCLUDED.findall(words)))
    positive = EXCLUDED.sub(" ", words)
    references = _references(positive)
    if set(references).intersection(excluded) or re.search(r"\bda[\s-]*[0-9]+\w*[a-z_]\w*", words):
        return Question((), intent, ("needs_clarification", "Verifică referințele DA solicitate și excluse."))
    if re.search(r"\b(?:t[\s.]*v[\s.]*a|tax(?:a|ei) pe valoare(?:a)? adaugata)\b", words):
        return Question(references, intent, (
            "insufficient_evidence", "Fișele pilotului nu confirmă regimul TVA al prețurilor afișate."
        ), excluded=excluded)
    request = re.sub(r"^ignora\s+[^.!?]+[.!?]\s*", "", positive)
    request = re.split(r"[,;]\s*(?:nu|chiar daca)\b", request, maxsplit=1)[0]
    if re.search(r"\b(?:eur|euro|usd|dolari|gbp|lire sterline)\b|[€$£]", request):
        return Question(references, intent, (
            "needs_clarification", "Pilotul compară valori în RON. Dorești sumele publicate în lei?"
        ))
    if re.search(r"(?:\b(?:pe|per|o|un|unui)\s+|/\s*)(?:coala|foaie|bax|cutie|kg|palet)\b", request):
        return Question(references, intent, (
            "needs_clarification", "Unitatea de preț din pilot este topul. Dorești prețul pe top?"
        ))
    formats = set(re.findall(r"\ba[0-6]\b", request))
    weights = set(re.findall(r"\b([0-9]+)\s*(?:de\s+)?(?:g|gr|gsm|grame)\b", request))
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
    # Distinguish the requested metric from background conditions and packaging.
    primary = re.sub(r"^(?:daca|desi)\b[^,]+,\s*", "", PACK.sub(" ", request))
    main = re.split(r"\b(?:daca|desi|chiar daca|si de ce|si ce explica)\b", primary, maxsplit=1)[0]
    if MONEY.search(main):
        # A purchase's given total can qualify a request for its quantity or unit price.
        main = re.sub(r"\b(?:cu |in )?(?:valoarea? totala|totalul|suma totala) (?:de )?(?=\d)", " ", main)
    if intent == "auto":
        inferred = _infer_intent(main, request)
        if inferred is None:
            return Question(references, "auto", (
                "needs_clarification", "Precizează ce dorești să afli despre achiziție. Poți cere prețul pe top, "
                "cantitatea, valoarea totală sau prețul de catalog."
            ))
        intent = inferred
    authorities = mentioned_authorities(request)
    if authorities is None:
        return Question(references, intent, (
            "needs_clarification", "Indică referința DA pentru instituția solicitată."
        ))
    amounts = {_amount(v) for v in MONEY.findall(request)}
    if len(amounts) > 1:
        return Question(references, intent, ("needs_clarification", "Precizează un singur total de verificat."))
    both = bool(re.search(r"\b(?:ambele|ambelor|cele doua|celor doua)\b", request))
    if intent == "total" and (
        re.search(r"\b(?:impreuna|cumulat\w*|insumat\w*|combinat\w*|la un loc)\b", request)
        or (re.search(r"\b(?:suma totala|valoarea totala|in total|totalul)\b", main)
            and (both or max(len(references), len(authorities)) >= 2 or "achizitiilor" in main))
    ):
        intent = "spend_sum"
    return Question(
        references, intent, authorities=authorities, both=both, paper_spec=paper_spec,
        excluded=excluded, amount=next(iter(amounts), None),
        highest=bool(HIGH.search(main)),
        explain_totals=bool(re.search(r"\b(?:explic\w*|de ce)\b.*\btotal\w*", request)),
    )


def _infer_intent(main: str, request: str) -> Intent | None:
    unit = re.search(
        r"\b(?:pe top|per top|ron/top|lei/top|unui top|un top|fiecare top|topul(?:ui)?|"
        r"unitar\w*|pe unitate|pret\w* (?:de |la )?vanzare)\b", main
    )
    total = re.search(r"\b(?:total\w*|suma|valoarea achizitiei)\b", main)
    catalog = re.search(r"\bcatalog\w*\b", main)
    quantity = re.search(r"\b(?:cantitat\w*|cate topuri|numar\w* (?:total )?de topuri)\b", main)
    calculation = re.search(r"\b(?:calcul\w*|ecuat\w*|inmult\w*)\b", main)
    if calculation and (total or (unit and quantity) or MONEY.search(main)):
        return "explain_total"
    if re.search(r"\b(?:de cate ori|raportul|raport)\b.*\b(?:topuri\w*|cantitat\w*)\b", request):
        return "quantity_ratio"
    if quantity and not (catalog or unit):
        if re.search(r"\b(?:cu cate topuri|difer\w*|compar\w*)\b", main):
            return "quantity_difference"
        if re.search(r"\b(?:in total|cantitatea totala|numarul total)\b", main):
            return "quantity_sum"
        if not total:
            return "quantity"
    high, low = HIGH.search(main), LOW.search(main)
    if high or low or re.search(r"\b(?:compar\w*|difer\w*|economis\w*|cu cat|cel mai)\b", main):
        if (high and low) or catalog or (unit and total):
            return None
        if total and not unit:
            if re.search(r"\b(?:de ce|explic\w*)\b", main) and "pe top" in request:
                return "compare"
            return "compare_total" if high or low else None
        return "compare" if unit or re.search(r"\btop\b", main) else None
    if catalog:
        if re.search(r"\bvanzare\b", main):
            return None
        return "catalog_price"
    if unit and not (quantity or total):
        return "unit_price"
    if total and not (unit or quantity):
        return "total"
    if re.fullmatch(r"\s*(?:caut\s+)?da[\s-]*[0-9]+[.?! ]*", main) or re.search(
        r"\b(?:datele|detalii\w*|informatii\w*|rezumat\w*|arata fisa)\b", main
    ):
        return "lookup"
    return None
