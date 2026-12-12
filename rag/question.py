"""Recognize the question types supported by the A4 answer module."""

from dataclasses import dataclass
from decimal import Decimal
import operator
import re
from typing import Literal, get_args

from .authorities import CONSTANTA, HOSPITAL, HOSPITALS, mentioned_authorities, normalize
from .period import AwardPeriod, award_period


Intent = Literal[
    "auto", "lookup", "unit_price", "catalog_price", "total", "explain_total", "quantity",
    "compare", "quantity_ratio", "quantity_difference", "quantity_sum", "compare_total", "spend_sum",
]
INTENTS = get_args(Intent)


@dataclass(frozen=True)
class MoneyFilter:
    field: Literal["amount_total", "sale_unit_price", "catalog_unit_price"]
    comparison: str
    value: Decimal

    def matches(self, amount: Decimal) -> bool:
        return getattr(operator, self.comparison)(amount, self.value)


@dataclass(frozen=True)
class Question:
    references: tuple[str, ...]
    intent: Intent
    issue: tuple[Literal["insufficient_evidence", "needs_clarification"], str] | None = None
    paper_spec: tuple[str | None, int | None, int | None] = (None, None, None)
    highest: bool = False
    explain_totals: bool = False
    excluded: tuple[str, ...] = ()
    money: MoneyFilter | None = None
    authorities: tuple[str, ...] = ()
    expected_count: int | None = None
    all_records: bool = False
    period: AwardPeriod | None = None

    @property
    def include_export_only(self) -> bool:
        """The default demo compares two complete cards, with a third for targeted queries."""
        return bool(
            self.references or self.excluded or ((self.all_records or self.period) and self.expected_count != 2)
            or self.expected_count == 3 or self.money
            or CONSTANTA in self.authorities or HOSPITALS in self.authorities
            or self.authorities == (HOSPITAL,)
        )


PACK = re.compile(
    r"\b([0-9]+)\s*(?:de\s+)?(?:coli|foi|file)\b"
    r"(?:\s*(?:/|pe\s+|per\s+)\s*top\b)?"
)
# Packaging (500 coli/top) is supported. A purchase size is a different filter.
QUANTITY_CONDITION = re.compile(
    r"\b\d+(?:[., ]\d+)*\s*(?:de\s+)?top(?:uri)?\b"
    r"|\bcantitat\w* (?:de |(?:mai (?:mar[ei]|mic\w*) |cel (?:mult|putin) )?(?:de |decat |sub |peste )?|[<>=]+\s*)\d"
)
HIGH = re.compile(r"\b(?:mai (?:mult|scump|mare|mari|ridicat)\w*|maxim\w*)\b")
LOW = re.compile(r"\b(?:mai (?:putin|ieftin|mic|scazut)\w*|minim\w*)\b")
REFERENCE = re.compile(r"\bda[\s-]*([0-9]+)\b")
EXCLUSION = r"\b(?:ignora|exclude|excluzand|fara|cu exceptia|in afara de)\b"
EXCLUDED = re.compile(
    rf"(?:{EXCLUSION}|\bnu|\bmai putin)\s+(?:(?:din|pentru|in|achizitia|achizitiei|cea din)\s+)*"
    r"da[\s-]*[0-9]+\b(?:\s*(?:,|si|sau)\s*da[\s-]*[0-9]+\b)*"
)
EXCLUDED_TOTAL = re.compile(
    rf"(?:{EXCLUSION}|\bnu|\bmai putin(?! de ))\s+(?:(?:cea|celei|achizitia|achizitiei|fisa|fisei) )?(?:de )?$"
)
MONEY = re.compile(
    r"(?<![\w.,])([0-9]{1,3}(?:[. ][0-9]{3})+(?:,[0-9]{1,2})?|[0-9]+(?:[.,][0-9]{1,2})?)"
    r"\s*(?:de\s+)?(?:ron|lei)\b(?P<rate>\s*(?:/\s*|(?:pe|per)\s+)(?:un\s+)?top\b)?"
)
COMPARISONS = {
    "lt": r"sub|mai putin de|mai mic\w* (?:de|decat)|<",
    "gt": r"peste|mai mult de|mai mar[ei] (?:de|decat)|>",
    "le": r"cel mult|maximum|maxim|pana la|<=|≤",
    "ge": r"cel putin|minimum|minim|>=|≥",
}
COMPARATOR = re.compile(
    r"(?<!\w)(?:" + "|".join(f"(?P<{key}>{pattern})" for key, pattern in COMPARISONS.items()) + r")\s*$"
)
RATE = re.compile(
    r"\b(?:pret\w* (?:de |din )?(?:catalog|vanzare)(?: (?:pe|per) top)?|"
    r"pret\w* unitar\w*|(?:pe|per) top|un top)"
    r"(?: (?:este|era|de|a fost|cu))?\s*$"
)
TOTAL_CONDITION = re.compile(r"\b(?:cu |in )?(?:valoarea? totala|totalul|suma totala) (?:de )?$")


def _money_filter(text: str, match: re.Match) -> tuple[MoneyFilter, str]:
    """Separate the filter from the requested metric before inferring the calculation."""
    before = text[:match.start()]
    if excluded := EXCLUDED_TOTAL.search(before):
        if match["rate"]:
            raise ValueError("Precizează referința DA a achiziției de exclus.")
        return MoneyFilter("amount_total", "ne", _amount(match[1])), before[:excluded.start()] + text[match.end():]
    op = COMPARATOR.search(before)
    if op:
        before = before[:op.start()]
    rate = RATE.search(before)
    field = "amount_total"
    if rate or match["rate"]:
        # Only the local price condition identifies the filter. The question
        # can ask for catalog price while identifying a purchase by sale price.
        field = "catalog_unit_price" if rate and "catalog" in rate[0] else "sale_unit_price"
        if rate:
            before = before[:rate.start()]
    elif (condition := TOTAL_CONDITION.search(before)) and re.search(
        r"\b(?:top\w*|unitar\w*|catalog\w*|cantitat\w*|pret\w*|total\w*|suma)\b", before[:condition.start()]
    ):
        before = before[:condition.start()]
    # Keep the amount for requests like "Arată calculul pentru 305 lei".
    main = before + match.group(0).removesuffix(match["rate"] or "") + text[match.end():]
    return MoneyFilter(field, op.lastgroup if op else "eq", _amount(match[1])), main


def _money_condition(request: str) -> tuple[MoneyFilter | None, str]:
    amounts = list(MONEY.finditer(request))
    money, metric = None, request
    if amounts:
        prefix = request[:amounts[0].start()]
        if len(amounts) > 1 or re.search(r"\b(?:intre|de la) [\d., ]+(?:si|pana la) |[\d.,]\s*[-–]\s*$", prefix):
            raise ValueError("Precizează o singură condiție în lei.")
        money, metric = _money_filter(request, amounts[0])
    # Reference exclusions are already removed, as are supported negative totals.
    if re.search(EXCLUSION, metric) or re.search(r"\bnu\b", metric):
        raise ValueError("Indică referința DA a achiziției de exclus.")
    return money, metric


COUNTS = {"doua": 2, "trei": 3, "patru": 4, "cinci": 5, "sase": 6, "sapte": 7, "opt": 8, "noua": 9, "zece": 10}
COUNT = re.compile(
    r"\b(" + "|".join(COUNTS) + r"|\d+)(?: de)? (?:achizitii|fise|spitale)\b"
    r"|\b(?:cele|celor) (doua|trei|2|3)\b"
)


def _population(text: str) -> tuple[int | None, bool]:
    count = 2 if re.search(r"\b(?:ambele|ambelor)\b", text) else None
    if match := COUNT.search(text):
        value = match[1] or match[2]
        count = int(value) if value.isdigit() else COUNTS[value]
    return count, bool(re.search(r"\b(?:toate|tuturor)\b", text))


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
    # Ignore background metrics without discarding excluded purchases or amounts.
    request = re.sub(r"^ignora (?:pret\w*|catalog\w*|cantitat\w*|total\w*)[^.!?\d]*[.!?]\s*", "", positive)
    request = re.split(r"[,;]\s*(?:nu (?=pret|cea din vanzare|catalog|cantitat|total)|chiar daca\b)",
                       request, maxsplit=1)[0]
    if re.search(r"\b(?:eur|euro|usd|dolari|gbp|lire sterline)\b|[€$£]", request):
        return Question(references, intent, (
            "needs_clarification", "Pilotul compară valori în RON. Dorești sumele publicate în lei?"
        ))
    if re.search(r"(?:\b(?:pe|per|o|un|unui)\s+|/\s*)(?:coala|foaie|bax|cutie|kg|palet)\b", request):
        return Question(references, intent, (
            "needs_clarification", "Unitatea de preț din pilot este topul. Dorești prețul pe top?"
        ))
    if QUANTITY_CONDITION.search(request):
        return Question(references, intent, (
            "needs_clarification", "Nu pot filtra după numărul de topuri. Indică referința DA sau instituția."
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
    try:
        money, metric = _money_condition(request)
        period = award_period(REFERENCE.sub(" ", MONEY.sub(" ", metric)))
    except ValueError as exc:
        return Question(references, intent, ("needs_clarification", str(exc)))
    # Distinguish the requested metric from background conditions and packaging.
    primary = re.sub(r"^(?:daca|desi)\b[^,]+,\s*", "", PACK.sub(" ", metric))
    main = re.split(r"\b(?:daca|desi|chiar daca|si de ce|si ce explica)\b", primary, maxsplit=1)[0]
    if intent == "auto":
        inferred = _infer_intent(main, request)
        if inferred is None and money:
            if money.field != "amount_total":
                inferred = "catalog_price" if money.field == "catalog_unit_price" else "unit_price"
            elif re.search(r"\b(?:cine a platit|care (?:sunt |este )?achiziti\w*)\b", main):
                inferred = "total"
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
    expected_count, all_records = _population(request)
    plural = (expected_count is not None or all_records or excluded or period or HOSPITALS in authorities
              or max(len(references), len(authorities)) >= 2 or "achizitiilor" in main
              or (money is not None and money.comparison != "eq"))
    if intent == "total" and (
        re.search(r"\b(?:impreuna|cumulat\w*|insumat\w*|combinat\w*|la un loc)\b", request)
        or (re.search(r"\b(?:suma totala|valoarea totala|in total|totalul)\b", main)
            and plural)
    ):
        intent = "spend_sum"
    return Question(
        references, intent, authorities=authorities, expected_count=expected_count, all_records=all_records,
        paper_spec=paper_spec, excluded=excluded, money=money, period=period,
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
