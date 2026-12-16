"""Recognize the question types supported by the A4 answer module."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from decimal import Decimal
import operator
import re
from typing import Literal, get_args

from .authorities import CONSTANTA, HOSPITAL, HOSPITALS, mask_buyers, mentioned_authorities, normalize
from .period import AwardPeriod, award_period


Intent = Literal[
    "auto", "lookup", "unit_price", "catalog_price", "total", "explain_total", "quantity",
    "compare", "quantity_ratio", "quantity_difference", "quantity_sum", "compare_total", "spend_sum", "weighted_price",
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
    pairwise_difference: bool = False
    rank_buyers: bool = False
    show_bani: bool = False
    invoice_mentioned: bool = False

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
LOW = re.compile(r"\b(?:mai (?:putin|ieftin|mic|scazut|redus)\w*|minim\w*)\b")
# A difference requires two observations. A minimum over a group is not
# a substitute, even if the request also contains "mai ieftin".
GAP = re.compile(r"\b(?:diferent\w*|difera|ecart\w*|decalaj\w*|economis\w*|cu cat|cu cati (?:lei|ron|bani))\b")
REFERENCE = re.compile(r"\bda[\s-]*([0-9]+)\b")
EXCLUSION = (
    r"\b(?:(?:ignor|elimin)(?:a|am|ati|and)?|(?:exclud|omit)(?:e|em|eti|and)?|"
    r"excluzand|exceptand|fara|cu exceptia|in afara de)\b"
)
# Unresolved subtraction or exclusion must not turn a mentioned DA into
# the *only* purchase selected. "Exclusiv" can also mean "only".
UNRESOLVED_EXCLUSION = re.compile(
    r"\b(?:exclus\w*|excluder\w*|(?:elimin|ignor)are\w*|omiter\w*|in afara|in lipsa|in absenta|"
    r"lasand la o parte|scad(?:e|em|eti|erea|and)|scoat(?:e|em|eti|erea))\b"
)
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
    rate = RATE.search(before.rstrip(", ") + " ")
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
    if re.search(r"\d\s*(?:de )?bani?\b", request):
        raise ValueError("Pentru filtrare, exprimă suma într-o singură valoare în lei.")
    amounts = list(MONEY.finditer(request))
    # Do not let an unparsed amount, a second bound, or a unitless
    # threshold turn into an unrestricted answer.
    remainder = MONEY.sub(" ", request)
    if (re.search(r"\d\s*(?:de )?(?:lei|ron)\b", remainder)
            or re.search(r"(?<!\w)(?:" + "|".join(COMPARISONS.values()) + r")\s*\d", remainder)
            or (amounts and re.match(r"\s+(?:si|sau)\s+\d+\b", request[amounts[0].end():]))):
        raise ValueError("Precizează o singură condiție numerică în lei, cu cel mult două zecimale.")
    money, metric = None, request
    if amounts:
        prefix = request[:amounts[0].start()]
        if len(amounts) > 1 or re.search(r"\b(?:intre|de la) [\d., ]+(?:si|pana la) |[\d.,]\s*[-–]\s*$", prefix):
            raise ValueError("Precizează o singură condiție în lei.")
        money, metric = _money_filter(request, amounts[0])
    # Reference exclusions are already removed, as are supported negative totals.
    if UNRESOLVED_EXCLUSION.search(metric):
        raise ValueError("Precizează ce referințe DA păstrez. Pentru o excludere, folosește «fără DA…».")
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
    for match in COUNT.finditer(text):
        value = match[1] or match[2]
        wanted = int(value) if value.isdigit() else COUNTS[value]
        if count is not None and count != wanted:
            raise ValueError("Precizează un singur număr de achiziții.")
        count = wanted
    return count, bool(re.search(r"\b(?:toate|tuturor)\b", text))


def _amount(value: str) -> Decimal:
    value = value.replace(" ", "")
    if "," in value or re.search(r"\.[0-9]{3}$", value):
        value = value.replace(".", "").replace(",", ".")
    return Decimal(value)


def _references(words: str) -> tuple[str, ...]:
    return tuple(dict.fromkeys("DA" + number for number in REFERENCE.findall(words)))


def _product_spec(request: str) -> tuple[str | None, int | None, int | None]:
    if re.search(r"\b(?:eur|euro|usd|dolari|gbp|lire sterline)\b|[€$£]", request):
        raise ValueError("Moneda din pilot este RON. Nu avem un curs de schimb documentat. Dorești valorile în lei?")
    if re.search(r"(?:\b(?:pe|per|o|un|unui)\s+|/\s*)(?:coala|foaie|bax|cutie|kg|palet)\b", request):
        raise ValueError("Unitatea de preț din pilot este topul. Dorești prețul pe top?")
    if QUANTITY_CONDITION.search(request):
        raise ValueError("Nu pot filtra după numărul de topuri. Indică referința DA sau instituția.")
    formats = set(re.findall(r"\ba[0-6]\b", request))
    weights = set(re.findall(r"\b([0-9]+)\s*(?:de\s+)?(?:g|gr|gsm|grame|gmp|grmp)\b", request))
    weights.update(re.findall(r"\bgramaj(?:ul)? (?:de )?([0-9]+)\b", request))
    packs = set(PACK.findall(request))
    if any(len(values) > 1 for values in (formats, weights, packs)):
        raise ValueError("Alege un singur format, gramaj și număr de coli pe top.")
    return (
        next(iter(formats)).upper() if formats else None,
        int(next(iter(weights))) if weights else None,
        int(next(iter(packs))) if packs else None,
    )


PER_RECORD = re.compile(r"\b(?:fiecare|fiecarei|fiecarui|separat|individual\w*)\b")
SUM_VERB = re.compile(r"\b(?:insum|totaliz)(?:eaza|ati|am|ez)\b|\badun(?:a|am|ati)\b")
SPEND_OBJECT = re.compile(
    r"(?:(?:toate|ambele|aceste|acele|cele|\d+|" + "|".join(COUNTS) + r") )*(?:de )?"
    r"(?:achiziti\w*|fis[ae]\w*|da[ -]?\d+|total(?:uri\w*|ul|e|a)?|valor\w*|valoar\w*|sum[ae]\w*|cheltuiel\w*)\b"
)
COUNT_REQUEST = re.compile(
    r"\b(?:(?:cate|cati|numara(?:ti)?) (?:din(?:tre)? )?(?:(?:aceste|acesti|acele|acei|cele|cei|toate|toti) )?"
    r"(?:(?:\d+|" + "|".join(COUNTS) + r") (?:de )?)?|numar(?:ul)?(?: total)? (?:(?:de|al) )?)"
    r"(?:achizitii\w*|fise\w*|institutii\w*|autoritati\w*|cumparatori\w*|inregistrari\w*|"
    r"comenzi\w*|contracte\w*|rezultat\w*|da(?:-?uri\w*)?)\b"
)


def _sum_intent(main: str) -> Intent | None:
    """A sum needs an additive quantity. Prices per unit are not additive."""
    if (PER_RECORD.search(main) or HIGH.search(main) or LOW.search(main) or GAP.search(main)
            or re.search(r"\b(?:pret\w*|catalog\w*|unitar\w*|pe top|per top|vanzare)\b", main)):
        return None
    if re.search(r"\b(?:topuri\w*|cantitat\w*)\b", main):
        if re.search(r"\b(?:totaluri\w*|valor\w*|valoar\w*|sum[ae]\w*|cheltuiel\w*)\b", main):
            return None
        return "quantity_sum"
    # A price filter may consume the entire object, leaving only "10 lei".
    # Require explicit evidence that the sum concerns spending.
    after_verb = SUM_VERB.split(main, maxsplit=1)[1].strip()
    return "spend_sum" if SPEND_OBJECT.match(after_verb) else None


def _auto_intent(main: str, request: str, money: MoneyFilter | None) -> Intent | None:
    if _WEIGHTED.search(main):
        if money or re.search(r"\b(?:catalog\w*|diferent\w*|compar\w*|total\w*|fiecare)\b", main):
            return None
        return "weighted_price"
    if SUM_VERB.search(main):
        return _sum_intent(main)
    # A price condition can consume 'pe top'. Restore its basis only
    # for a price ranking with no other explicit requested field.
    if (money and money.field == "sale_unit_price" and (HIGH.search(main) or LOW.search(main))
            and not re.search(r"\b(?:total\w*|suma|cantitat\w*|catalog\w*|topuri\w*)\b", main)):
        main += " pe top"
    inferred = _infer_intent(main, request)
    if inferred is None and money and not (HIGH.search(main) or LOW.search(main)):
        if money.field != "amount_total":
            inferred = "catalog_price" if money.field == "catalog_unit_price" else "unit_price"
        elif re.search(r"\b(?:cine a platit|care (?:sunt |este )?achiziti\w*)\b", main):
            inferred = "total"
    return inferred


def _resolve_intent(query: Question, request: str, main: str, buyers: tuple[str, ...]) -> Question:
    intent = query.intent
    if intent == "auto":
        inferred = _auto_intent(main, request, query.money)
        if inferred is None:
            return Question(query.references, "auto", (
                "needs_clarification", "Precizează ce dorești să afli despre achiziție. Poți cere prețul pe top, "
                "cantitatea, valoarea totală sau prețul de catalog."
            ))
        intent = inferred
    authorities = mentioned_authorities(request)
    if authorities is None:
        return Question(query.references, intent, (
            "needs_clarification", "Indică referința DA pentru instituția solicitată."
        ))
    authorities = tuple(dict.fromkeys((*buyers, *authorities)))
    plural = (query.expected_count is not None or query.all_records or query.excluded
              or query.period or HOSPITALS in authorities or "achizitiilor" in main
              or max(len(query.references), len(authorities)) >= 2
              or (query.money is not None and query.money.comparison != "eq"))
    if intent == "total" and not PER_RECORD.search(main) and (
        re.search(r"\b(?:impreuna|cumulat\w*|insumat\w*|combinat\w*|la un loc)\b", request)
        or (re.search(r"\b(?:suma|valoarea totala|in total|totalul)\b", main) and plural)
        or (authorities and re.search(r"\bin total\b", main))
    ):
        intent = "spend_sum"
    return replace(
        query, intent=intent, authorities=authorities,
        highest=bool(HIGH.search(main)) and not (
            intent == "compare" and re.search(r"\btotal\w*\b", main) and "pe top" not in main
        ),
        rank_buyers=intent == "compare_total" and bool(re.search(
            r"\b(?:cine|instituti\w*|autoritat\w*|cumparator\w*)\b", main
        )),
        pairwise_difference=bool(GAP.search(main)),
        show_bani=bool(re.search(r"\b(?:in|cati) bani\b", main)),
        explain_totals=bool(re.search(r"\b(?:explic\w*|de ce)\b", request)
                            and re.search(r"\btotal\w*", request)),
    )


def interpret(question: str, intent: Intent, *, records: Sequence[Mapping] = ()) -> Question:
    words, buyers = mask_buyers(normalize(question), records)
    excluded = _references(" ".join(EXCLUDED.findall(words)))
    positive = EXCLUDED.sub(" ", words)
    references = _references(positive)
    if (set(references).intersection(excluded)
            or re.search(r"\bda\b(?!-mi\b)|\bda\d+\w*[a-z_]\w*", REFERENCE.sub(" ", words))):
        return Question((), intent, ("needs_clarification", "Verifică referințele DA solicitate și excluse."))
    if re.search(r"\b(?:t[\s.]*v[\s.]*a|tax(?:a|ei) pe valoare(?:a)? adaugata)\b", words):
        return Question(references, intent, (
            "insufficient_evidence", "Fișele pilotului nu confirmă regimul TVA al prețurilor afișate."
        ), excluded=excluded)
    # Ignore background metrics without discarding excluded purchases or amounts.
    request = re.sub(r"^ignora (?:pret\w*|catalog\w*|cantitat\w*|total\w*)[^.!?\d]*[.!?]\s*", "", positive)
    request = re.split(r"[,;]\s*(?:nu (?=pret|cea din vanzare|catalog|cantitat|total)|chiar daca\b)",
                       request, maxsplit=1)[0]
    try:
        paper_spec = _product_spec(request)
        expected_count, all_records = _population(request)
        money, metric = _money_condition(request)
        period = award_period(REFERENCE.sub(" ", MONEY.sub(" ", metric)))
    except ValueError as exc:
        return Question(references, intent, ("needs_clarification", str(exc)))
    # Distinguish the requested metric from background conditions and packaging.
    primary = re.sub(r"^(?:daca|desi)\b[^,]+,\s*", "", PACK.sub(" ", metric))
    main = re.split(r"\b(?:daca|desi|chiar daca|si de ce|si ce explica)\b", primary, maxsplit=1)[0]
    if unsupported := _unsupported_operation(main, request):
        return Question(references, intent, ("needs_clarification", unsupported))
    query = Question(
        references, intent, expected_count=expected_count, all_records=all_records,
        paper_spec=paper_spec, excluded=excluded, money=money, period=period,
        invoice_mentioned=bool(re.search(r"\bfactur\w*\b", request)),
    )
    resolved = _resolve_intent(query, request, main, buyers)
    if query.invoice_mentioned and (resolved.intent != "quantity" or money or resolved.issue):
        return Question(references, intent, (
            "needs_clarification", "Fișele nu includ factura. Poți cere valoarea totală din export."
        ), excluded=excluded)
    return resolved


_WEIGHTED = re.compile(
    r"\b(?:pret\w* mediu ponderat(?: pe top| unitar)|pret\w* pe top mediu ponderat|"
    r"media ponderata a preturilor(?: de vanzare)? pe top)\b"
)


def _unsupported_operation(main: str, request: str) -> str | None:
    """A detected filter cannot stand in for the statistic or grouping requested."""
    # Check the whole request, including conditions. The published total is
    # not evidence of an estimate, invoice or transfer, even if amounts match.
    if re.search(r"\b(?:estim\w*|buget\w*|preconiz\w*|prevazut\w*)\b", request):
        return "Fișele nu confirmă estimarea sau bugetul. Poți cere valoarea totală publicată."
    if re.search(r"\b(?:virat\w*|virament\w*|transfer\w*|decont\w*|prin banca|extras\w* de cont|"
                 r"ordin\w* de plata|(?:ne)?achit\w*|neplatit\w*|plata (?:a fost )?efectuat\w*|"
                 r"(?:platit\w*|plata) efectiv\w*|efectiv platit\w*)\b",
                 request):
        return "Totalul publicat nu confirmă plata efectivă. Poți cere totalul din export."
    # Counting and grouping can be requested before or after a conditional
    # clause. Inspect them before discarding context for metric selection.
    if COUNT_REQUEST.search(request):
        return "Pot afișa valorile pe achiziție, dar nu pot număra înregistrări sau cumpărători."
    statistic = _WEIGHTED.sub("", request, count=1) if _WEIGHTED.search(main) else request
    if re.search(r"\b(?:medi[uaei]|mediile|median\w*|procent\w*|percentil\w*|quartil\w*|"
                 r"cuartil\w*|deviati\w*|abaterea standard|dispersi\w*)\b|%", statistic):
        if re.search(r"\bpret\w* mediu pe top\b", main):
            return "Pentru o medie pe cantități, cere prețul mediu ponderat pe top și indică referințele DA."
        return "Această statistică nu este disponibilă. Poți cere valori individuale sau o sumă."
    if re.search(r"\b(?:furnizor\w*|cpv|grup(?:am|eaza|ati|and|are\w*)|(?:pe|per|dupa|fiecare|fiecarei|fiecarui) "
                 r"(?:instituti\w*|autoritat\w*|cumparator\w*|an|ani|luna|luni|trimestr\w*))\b", request):
        return "Pot afișa valorile pe achiziție. Pentru o sumă, precizează un singur grup de fișe."
    high, low = HIGH.search(main), LOW.search(main)
    if (re.search(r"\b(?:ordonat\w*|sortat\w*|crescator|descrescator|primul|prima|ultim\w*|"
                  r"al doilea|a doua|al treilea|a treia|cele mai \w+ (?:doua|trei|patru|cinci|\d+))\b", main)
            or (high and low) or (re.search(r"\b(?:cel|cea|cei|cele) mai\b", main) and not (high or low))):
        return "Poți cere un singur minim sau maxim în grupul de achiziții."
    return None


def _quantity_intent(main: str, total: bool) -> Intent | None:
    if GAP.search(main) or re.search(r"\b(?:cu cate topuri|difer\w*|compar\w*)\b", main):
        return "quantity_difference"
    if re.search(r"\b(?:in total|cantitatea totala|numarul total)\b", main):
        return "quantity_sum"
    return None if total else "quantity"


def _infer_intent(main: str, request: str) -> Intent | None:
    unit = re.search(
        r"\b(?:pe top|per top|ron/top|lei/top|unui top|un top|fiecare top|topul(?:ui)?|"
        r"unitar\w*|pe unitate|pret\w* (?:de |la )?vanzare)\b", main
    )
    total = re.search(r"\b(?:total\w*|sum(?:a|e|ele)|valoarea achizitiei|valoarea? atribuita)\b", main)
    catalog = re.search(r"\bcatalog\w*\b", main)
    quantity = re.search(r"\b(?:cantitat\w*|cate topuri|numar\w* (?:total )?de topuri)\b", main)
    calculation = re.search(r"\b(?:calcul\w*|ecuat\w*|inmult\w*)\b", main)
    if calculation and (total or (unit and quantity) or MONEY.search(main)):
        return "explain_total"
    if re.search(r"\b(?:de cate ori|raportul|raport)\b.*\b(?:topuri\w*|cantitat\w*)\b", request):
        return "quantity_ratio"
    if total and not (catalog or quantity or unit) and re.search(r"\b(?:de ce|explic\w*)\b", main):
        if not (HIGH.search(main) or LOW.search(main)) and not re.search(
            r"\b(?:totaluri\w*|difera|diferent\w*|diferit\w*)\b", main
        ):
            return "explain_total"
        return "compare"
    if (re.search(r"\b(?:au costat|au cheltuit|au platit|costa)\b", main)
            and re.search(r"\b(?:impreuna|la un loc|cumulat)\b", main)
            and not (catalog or quantity or unit or HIGH.search(main) or LOW.search(main) or GAP.search(main))):
        return "total"
    if quantity and (HIGH.search(main) or LOW.search(main)):
        return None
    if quantity and not (catalog or unit):
        return _quantity_intent(main, bool(total))
    high, low = HIGH.search(main), LOW.search(main)
    if high or low or GAP.search(main) or re.search(r"\b(?:compar\w*|difer\w*|cel mai)\b", main):
        if (high and low) or catalog or (unit and total):
            return None
        if total and not unit:
            if re.search(r"\b(?:de ce|explic\w*)\b", main) and "pe top" in request:
                return "compare"
            return "compare_total" if (high or low) and not GAP.search(main) else None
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
