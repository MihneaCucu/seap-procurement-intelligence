"""Build answers from the evidence in already retrieved procurement cards."""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from decimal import Decimal
import re
from typing import Literal

from .authorities import HOSPITAL, HOSPITALS, PILOT_AUTHORITIES, authority_name
from .provenance import SPEC, conflicting_locations, location, mismatch
from .question import INTENTS, Intent, Question, interpret


Status = Literal["ok", "no_match", "insufficient_evidence", "needs_clarification", "model_unavailable"]


@dataclass(frozen=True)
class Evidence:
    id: str
    url: str
    fields: frozenset[str]
    kind: str | None = None
    excerpt: str | None = None
    resource_id: str | None = None
    source_sheet: str | None = None
    source_row_number: int | None = None
    verified_at: str | None = None


@dataclass(frozen=True)
class PriceRow:
    procurement_reference: str
    currency: str | None
    amount_total: Decimal | None
    quantity: Decimal | None
    unit: str | None
    sale_unit_price: Decimal | None
    catalog_unit_price: Decimal | None


@dataclass(frozen=True)
class Fact:
    id: str
    text: str
    evidence_ids: tuple[str, ...]


FactSelector = Callable[[str, tuple[Fact, ...]], Sequence[str]]


@dataclass(frozen=True)
class Answer:
    status: Status
    explanation: str
    rows: tuple[PriceRow, ...] = ()
    facts: tuple[Fact, ...] = ()
    evidence: tuple[Evidence, ...] = ()
    highlights: tuple[Fact, ...] = ()


@dataclass(frozen=True)
class _Card:
    row: PriceRow
    evidence: tuple[Evidence, ...]
    paper_spec: tuple[str, int, int] | None
    issue: str | None = None
    incompatible: bool = False

    def sources_for(self, *fields: str) -> tuple[str, ...]:
        """Prefer a source that supports the entire fact."""
        complete = next((item.id for item in self.evidence if item.fields.issuperset(fields)), None)
        if complete is not None:
            return (complete,)
        sources = []
        for field in fields:
            source = next((item.id for item in self.evidence if field in item.fields), None)
            if source is None:
                return ()
            sources.append(source)
        return tuple(dict.fromkeys(sources))


REQUESTED_FIELDS = {
    "unit_price": "sale_unit_price",
    "catalog_price": "catalog_unit_price",
    "total": "amount_total",
    "quantity": "quantity",
}
PAPER_FIELDS = ("paper_size", "grammage_gsm", "sheets_per_ream")
PRICE_FIELDS = ("sale_unit_price", "unit", "currency")
LABELS = {
    "amount_total": "valoare totală",
    "quantity": "cantitate oferită",
    "sale_unit_price": "preț de vânzare",
    "catalog_unit_price": "preț de catalog",
}


def _decimal(value: object, field: str, reference: str) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, str) and re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", value):
        return Decimal(value)
    raise ValueError(f"{reference}: {field} trebuie să fie un șir zecimal pozitiv sau zero.")


def _read_card(record: Mapping, conflicts: set[tuple]) -> _Card:
    reference = record.get("procurement_reference")
    if not isinstance(reference, str) or not re.fullmatch(r"DA[0-9]+", reference):
        raise ValueError("Fișa trebuie să conțină o referință DA validă.")

    evidence = []
    issue = None
    incompatible = False
    for item in record.get("evidence", ()):
        source_id = item.get("id")
        if not isinstance(source_id, str) or not source_id.strip():
            raise ValueError(f"{reference}: dovada trebuie să aibă un ID.")
        # Existing fixtures use DA123.sicap. Opaque identifiers require a declared owner.
        owner = item.get("procurement_reference")
        prefix = re.match(r"^(DA[0-9]+)(?:[.:/_-]|$)", source_id, re.IGNORECASE)
        if (prefix and prefix[1].upper() != reference) or (owner is not None and owner != reference):
            issue = f"O dovadă atribuită fișei {reference} indică altă achiziție."
            continue
        if not prefix and owner is None:
            issue = f"Nu se poate verifica achiziția pentru o dovadă din {reference}."
            continue
        supported = item.get("fields")
        if not isinstance(supported, (list, tuple)) or not all(isinstance(field, str) for field in supported):
            raise ValueError(f"{reference}: câmpurile dovezii {source_id} trebuie să fie o listă de nume.")
        if location(item) in conflicts:
            issue = f"Aceeași sursă este atribuită mai multor achiziții, inclusiv {reference}."
            continue
        if problem := mismatch(record, item):
            incompatible |= problem in SPEC
            issue = f"Datele din {reference} nu concordă cu sursa verificată în pilot."
            continue
        evidence.append(Evidence(
            source_id,
            item["url"],
            frozenset(supported),
            kind=item.get("kind"),
            excerpt=item.get("excerpt"),
            resource_id=item.get("resource_id"),
            source_sheet=item.get("source_sheet"),
            source_row_number=item.get("source_row_number"),
            verified_at=item.get("verified_at"),
        ))
    fields = frozenset.union(frozenset(), *(source.fields for source in evidence))

    currency = record.get("currency") if "currency" in fields else None
    if currency is not None and not re.fullmatch(r"[A-Z]{3}", currency):
        raise ValueError(f"{reference}: moneda trebuie exprimată ca un cod ISO de trei litere.")
    unit = record.get("unit") if "unit" in fields else None

    def value(field: str, prerequisites: bool) -> Decimal | None:
        number = _decimal(record.get(field), field, reference)
        return number if field in fields and prerequisites else None

    row = PriceRow(
        reference,
        currency,
        value("amount_total", bool(currency)),
        value("quantity", bool(unit)),
        unit,
        value("sale_unit_price", bool(currency and unit)),
        value("catalog_unit_price", bool(currency and unit)),
    )
    spec = None
    if fields.issuperset(PAPER_FIELDS):
        size, grammage, sheets = (record.get(field) for field in PAPER_FIELDS)
        if isinstance(size, str) and type(grammage) is int and type(sheets) is int:
            if size and grammage > 0 and sheets > 0:
                spec = (size.upper(), grammage, sheets)
    # Preserve the independently published total. Neither operand can be
    # trusted if the product disagrees with that total.
    if problem := _sale_issue(row):
        issue = problem
        row = replace(row, quantity=None, sale_unit_price=None)
        # A citation for a separate field (e.g. catalog price) can quote both
        # disputed operands in its free-text excerpt.
        disputed = {"quantity", "sale_unit_price"}
        evidence = [
            source if source.fields.isdisjoint(disputed)
            else replace(source, fields=source.fields - disputed, excerpt=None)
            for source in evidence
        ]
    return _Card(row, tuple(evidence), spec, issue, incompatible)


def _format(value: Decimal) -> str:
    return format(value, "f").replace(".", ",")


def _row_facts(card: _Card) -> list[Fact]:
    facts = []
    row = card.row
    facts_to_render = (
        ("amount_total", ("currency",), row.currency),
        ("sale_unit_price", ("unit", "currency"), f"{row.currency}/{row.unit}"),
        ("quantity", ("unit",), row.unit),
        ("catalog_unit_price", ("unit", "currency"), f"{row.currency}/{row.unit}"),
    )
    for field, qualifiers, unit_label in facts_to_render:
        amount = getattr(row, field)
        if amount is not None:
            facts.append(Fact(
                f"{row.procurement_reference}.{field}",
                f"{row.procurement_reference} — {LABELS[field]} {_format(amount)} {unit_label}.",
                card.sources_for(field, *qualifiers),
            ))
    return facts


def _total_breakdown(card: _Card) -> Fact | None:
    row = card.row
    if row.currency != "RON" or row.unit != "top":
        return None
    if row.quantity is None or row.sale_unit_price is None or row.amount_total is None:
        return None
    if row.quantity <= 0 or row.sale_unit_price <= 0 or row.quantity * row.sale_unit_price != row.amount_total:
        return None
    return Fact(
        f"comparison.{row.procurement_reference}.total",
        f"{row.procurement_reference} — {_format(row.quantity)} top × "
        f"{_format(row.sale_unit_price)} RON/top = {_format(row.amount_total)} RON.",
        card.sources_for("quantity", "amount_total", *PRICE_FIELDS),
    )


def _quantity_comparison(
    cards: tuple[_Card, ...], *, difference: bool = False
) -> tuple[Status, str, list[Fact]]:
    if len(cards) != 2:
        return "needs_clarification", "Alege două achiziții pentru a compara cantitățile.", []
    if any(card.row.quantity is None or card.row.quantity <= 0 for card in cards):
        return "insufficient_evidence", "Avem nevoie de ambele cantități cumpărate pentru a le compara.", []
    if any(card.row.unit != "top" for card in cards):
        return "needs_clarification", "Ambele cantități trebuie exprimate în topuri.", []
    larger, smaller = sorted((card.row for card in cards), key=lambda row: row.quantity, reverse=True)
    sources = tuple(source for card in cards for source in card.sources_for("quantity", "unit"))
    if difference:
        delta = larger.quantity - smaller.quantity
        message = (
            f"Diferența dintre {larger.procurement_reference} și {smaller.procurement_reference} "
            f"este de {_format(delta)} {'top' if delta == 1 else 'topuri'}."
        )
    elif larger.quantity == smaller.quantity:
        message = f"{larger.procurement_reference} și {smaller.procurement_reference} au aceeași cantitate."
    elif larger.quantity % smaller.quantity == 0:
        ratio = larger.quantity // smaller.quantity
        message = (
            f"{larger.procurement_reference} a avut o cantitate de {_format(ratio)} de ori mai mare "
            f"decât {smaller.procurement_reference}."
        )
    else:
        message = (
            f"Raportul cantităților pentru {larger.procurement_reference} și {smaller.procurement_reference} "
            f"este {_format(larger.quantity)} / {_format(smaller.quantity)}."
        )
    explanation = "Am comparat cantitățile din cele două fișe."
    key = "comparison.quantity_difference" if difference else "comparison.quantity"
    return "ok", explanation, [Fact(key, message, sources)]


def _quantity_sum(cards: tuple[_Card, ...]) -> tuple[Status, str, list[Fact]]:
    if any(c.row.quantity is None for c in cards):
        return "insufficient_evidence", "Lipsește cel puțin o cantitate. Suma în lei nu indică numărul de topuri.", []
    if any(c.row.unit != "top" for c in cards):
        return "needs_clarification", "Toate cantitățile trebuie exprimate în topuri.", []
    if any(c.paper_spec is None for c in cards):
        return "insufficient_evidence", "Ambalajul trebuie confirmat pentru toate fișele.", []
    if len({c.paper_spec for c in cards}) > 1:
        return "needs_clarification", "Alege fișe cu același format, gramaj și ambalaj.", []
    amount = sum(c.row.quantity for c in cards)
    sources = tuple(source for c in cards for source in c.sources_for("quantity", "unit"))
    fact = Fact("comparison.quantity_sum", f"În total s-au cumpărat {_format(amount)} topuri.", sources)
    return "ok", "Am însumat cantitățile din fișele selectate.", [fact]


def _spend_sum(cards: tuple[_Card, ...]) -> tuple[Status, str, list[Fact]]:
    if len(cards) < 2:
        return "needs_clarification", "Alege cel puțin două achiziții pentru însumare.", []
    if any(c.row.amount_total is None for c in cards):
        return "insufficient_evidence", "Lipsește cel puțin un total. Nu putem calcula suma completă.", []
    if any(c.row.currency != "RON" for c in cards):
        return "needs_clarification", "Alege fișe cu totalurile în RON.", []
    amount = sum(c.row.amount_total for c in cards)
    sources = tuple(source for c in cards for source in c.sources_for("amount_total", "currency"))
    message = f"Cele {len(cards)} achiziții însumează {_format(amount)} RON."
    return "ok", "Am însumat valorile totale publicate.", [Fact("comparison.spend_sum", message, sources)]


def _compare_totals(cards: tuple[_Card, ...], highest: bool) -> tuple[Status, str, list[Fact]]:
    if len(cards) < 2 or any(c.row.amount_total is None for c in cards):
        return "insufficient_evidence", "Comparația necesită cel puțin două fișe cu totaluri documentate.", []
    if any(c.row.currency != "RON" for c in cards):
        return "needs_clarification", "Alege fișe cu totalurile în RON.", []
    target = (max if highest else min)(c.row.amount_total for c in cards)
    refs = sorted(c.row.procurement_reference for c in cards if c.row.amount_total == target)
    adjective = "mare" if highest else "mic"
    verb = "are" if len(refs) == 1 else "au la egalitate"
    message = f"{', '.join(refs)} {verb} cel mai {adjective} total publicat, de {_format(target)} RON."
    sources = tuple(source for c in cards for source in c.sources_for("amount_total", "currency"))
    return "ok", "Am comparat valorile totale din export.", [Fact("comparison.amount_total", message, sources)]


def _sale_issue(row: PriceRow) -> str | None:
    if (row.sale_unit_price is not None and row.sale_unit_price <= 0) or (
        row.quantity is not None and row.quantity <= 0
    ):
        return f"Prețul sau cantitatea din {row.procurement_reference} nu este pozitivă."
    if row.sale_unit_price is not None and row.quantity is not None and row.amount_total is not None:
        if row.sale_unit_price * row.quantity != row.amount_total:
            return f"Prețul, cantitatea și totalul din {row.procurement_reference} nu concordă."
    return None


def _price_message(rows: tuple[PriceRow, ...], highest: bool) -> str:
    ranked = sorted(rows, key=lambda row: row.sale_unit_price, reverse=highest)
    best = ranked[0]
    adjective = "mare" if highest else "mic"
    tied = [row.procurement_reference for row in ranked if row.sale_unit_price == best.sale_unit_price]
    if len(tied) > 1:
        return f"Cel mai {adjective} preț afișat este la egalitate între {', '.join(tied)}."
    message = f"{best.procurement_reference} are cel mai {adjective} preț de vânzare afișat"
    if len(ranked) != 2:
        return message + " dintre fișele găsite."
    delta = abs(ranked[1].sale_unit_price - best.sale_unit_price)
    direction = "mult" if highest else "puțin"
    return f"{message}, cu {_format(delta)} RON/top mai {direction} decât {ranked[1].procurement_reference}."


def _comparison(cards: tuple[_Card, ...], request: Question) -> tuple[Status, str, list[Fact]]:
    rows = tuple(card.row for card in cards)
    if len(rows) < 2:
        return "insufficient_evidence", "Comparația necesită cel puțin două achiziții.", []
    missing = [row.procurement_reference for row in rows if row.sale_unit_price is None]
    if missing:
        return "insufficient_evidence", f"Prețul de vânzare pe unitate lipsește pentru {', '.join(missing)}.", []
    if any(card.paper_spec is None for card in cards):
        return "insufficient_evidence", "Formatul, gramajul și ambalajul trebuie confirmate pentru fiecare fișă.", []
    if len({card.paper_spec for card in cards}) > 1:
        return "needs_clarification", "Alege fișe cu același format, gramaj și ambalaj.", []
    if any(card.paper_spec[0] != "A4" for card in cards):
        return "needs_clarification", "Alege fișe cu hârtie în format A4.", []
    if any(row.currency != "RON" or row.unit != "top" for row in rows):
        return "needs_clarification", "Pentru comparația A4, alege fișe cu prețul de vânzare în RON/top.", []

    if request.explain_totals and len(rows) != 2:
        return "needs_clarification", "Alege două achiziții pentru a explica diferența dintre totaluri.", []
    if request.explain_totals and any(row.quantity is None or row.amount_total is None for row in rows):
        return "insufficient_evidence", "Pentru a explica totalurile lipsesc cantități sau valori totale.", []
    message = _price_message(rows, request.highest)
    source_ids = tuple(dict.fromkeys(
        source_id for card in cards for source_id in card.sources_for(*PRICE_FIELDS, *PAPER_FIELDS)
    ))
    facts = [Fact("comparison.unit_price", message, source_ids)]
    if len(rows) == 2:
        _, _, quantity_facts = _quantity_comparison(cards)
        facts.extend(quantity_facts)
        facts.extend(fact for card in cards if (fact := _total_breakdown(card)) is not None)

    return "ok", "Comparația folosește prețurile de vânzare afișate pentru fișele găsite.", facts


def _by_authority(records: Sequence[Mapping], request: Question) -> list[Mapping] | Answer:
    names = [authority_name(record) for record in records]
    for record, name in zip(records, names):
        expected = PILOT_AUTHORITIES.get(record["procurement_reference"])
        if expected and name and name != expected:
            return Answer("insufficient_evidence", "Instituția nu corespunde referinței DA din pilot.")
    selected = set()
    for wanted in request.authorities:
        if wanted in (HOSPITAL, HOSPITALS):
            matches = {name for name in names if name.startswith(("spital ", "spitalul "))}
        else:
            matches = {wanted}.intersection(names)
        if not matches:
            return Answer("no_match", "Nu am găsit instituția cerută în fișele selectate.")
        if len(matches) > 1 and wanted != HOSPITALS:
            return Answer("needs_clarification", "Precizează localitatea spitalului sau referința DA.")
        selected.update(matches)
    result = [record for record, name in zip(records, names) if name in selected]
    if request.references and len(result) != len(records):
        return Answer("no_match", "Referințele DA și instituțiile cerute nu corespund.")
    return result


def _by_money(cards: tuple[_Card, ...], request: Question) -> tuple[_Card, ...] | Answer:
    money = request.money
    if money is None:
        return cards
    matches = []
    missing = False
    for card in cards:
        row = card.row
        amount = getattr(row, money.field)
        if row.currency != "RON" or (money.field != "amount_total" and row.unit != "top") or amount is None:
            missing = True
        elif money.matches(amount):
            matches.append(card)
    # A documented price is a valid individual hit. A sum needs a complete population.
    if missing and (not matches or request.all_records or request.intent in ("quantity_sum", "spend_sum")):
        return Answer("insufficient_evidence", "Nu putem verifica filtrul în lei pentru toate fișele.")
    if not matches:
        return Answer("no_match", "Nicio fișă nu corespunde condiției în lei.")
    if money.field == "amount_total" and money.comparison == "eq" and (len(matches) > 1 or len(request.references) > 1):
        return Answer("needs_clarification", "Precizează o singură referință DA pentru acest total.")
    return tuple(matches)


def _scope_cards(
    records: Sequence[Mapping], request: Question, selected_references: Sequence[str] | None,
) -> tuple[_Card, ...] | Answer:
    """Restrict the answer to supported records before making any facts available."""
    for record in records:
        if not isinstance(record, Mapping):
            raise ValueError("Fiecare fișă trebuie să fie un obiect JSON.")
        if not isinstance(record.get("procurement_reference"), str):
            raise ValueError("Fiecare fișă trebuie să conțină o referință DA.")
    # A disputed source remains disputed even if a DA or buyer filter hides one owner.
    conflicts = conflicting_locations(records)
    if selected_references is not None:
        selected = set(selected_references)
        records = [r for r in records if r["procurement_reference"] in selected]
        if selected.difference(r["procurement_reference"] for r in records):
            return Answer("no_match", "Nu am găsit toate fișele selectate.")
    records = [r for r in records if r["procurement_reference"] not in request.excluded]
    references = set(request.references)
    if references:
        records = [record for record in records if record.get("procurement_reference") in references]
        found = {record["procurement_reference"] for record in records}
        missing = [reference for reference in request.references if reference not in found]
        if missing:
            return Answer("no_match", f"Referințe indisponibile în extrasul A4: {', '.join(missing)}.")
    if not records:
        return Answer("no_match", "Nu am găsit o fișă potrivită în extrasul A4 disponibil.")

    if request.issue:
        return Answer(*request.issue)
    if request.authorities:
        filtered = _by_authority(records, request)
        if isinstance(filtered, Answer):
            return filtered
        records = filtered

    if request.period:
        dated = []
        for record in records:
            included = request.period.includes(record)
            if included is None:
                return Answer("insufficient_evidence", "Lipsește o dată de atribuire validă pentru perioada cerută.")
            if included:
                dated.append(record)
        if not dated or (references and len(dated) != len(records)):
            return Answer("no_match", "Nu am găsit achizițiile cerute în perioada indicată în extrasul A4.")
        records = dated

    cards = tuple(_read_card(record, conflicts) for record in records)
    if any(card.incompatible for card in cards):
        return Answer("needs_clarification", "Verifică moneda, unitatea și specificațiile față de sursele pilotului.")
    scoped = _by_money(cards, request)
    if isinstance(scoped, Answer):
        return scoped
    if request.expected_count is not None and len(scoped) != request.expected_count:
        return Answer("needs_clarification", f"Precizează referințele DA pentru cele {request.expected_count} fișe.")
    return scoped


def answer_question(
    question: str,
    records: Sequence[Mapping],
    *,
    intent: Intent = "auto",
    select_facts: FactSelector | None = None,
    selected_references: Sequence[str] | None = None,
) -> Answer:
    """Infer the requested calculation. Use intent='lookup' to list facts without comparing."""
    if not question.strip():
        return Answer("needs_clarification", "Introdu o întrebare despre achizițiile A4.")
    if intent not in INTENTS:
        raise ValueError(f"Tip de răspuns necunoscut: {intent}")

    request = interpret(question, intent)
    scoped = _scope_cards(records, request, selected_references)
    if isinstance(scoped, Answer):
        return scoped
    cards = scoped
    rows = tuple(card.row for card in cards)
    if len({row.procurement_reference for row in rows}) != len(rows):
        raise ValueError("Rezultatul căutării trebuie să conțină cel mult o fișă per referință DA.")
    evidence = tuple(source for card in cards for source in card.evidence)
    if len({source.id for source in evidence}) != len(evidence):
        raise ValueError("ID-urile dovezilor trebuie să fie unice între fișele recuperate.")

    facts = [fact for card in cards for fact in _row_facts(card)]
    status: Status = "ok"
    explanation = "Valorile de mai jos provin din fișele disponibile în extrasul A4."
    highlights: list[Fact] = []
    if request.intent == "spend_sum" and len(cards) == 1 and (
        request.money or request.period or request.authorities or request.excluded
    ):
        request = replace(request, intent="total")
    field = REQUESTED_FIELDS.get(request.intent)
    if request.intent == "quantity_sum" and len(cards) == 1:
        field = "quantity"
    issues = [card.issue for card in cards if card.issue]
    if issues:
        status, explanation = "insufficient_evidence", " ".join(issues)
    elif any(value is not None for value in request.paper_spec) and any(
        card.paper_spec is None for card in cards
    ):
        status = "insufficient_evidence"
        explanation = "Specificațiile cerute nu sunt confirmate în toate fișele recuperate."
    elif any(
        expected is not None and actual != expected
        for card in cards if card.paper_spec is not None
        for expected, actual in zip(request.paper_spec, card.paper_spec)
    ):
        status = "needs_clarification"
        explanation = "Fișele recuperate nu corespund specificațiilor cerute în întrebare."
    elif request.intent == "spend_sum":
        status, explanation, highlights = _spend_sum(cards)
        facts = highlights + facts
    elif request.intent == "compare_total":
        status, explanation, highlights = _compare_totals(cards, request.highest)
        facts = highlights + facts
    elif request.intent == "quantity_sum" and len(cards) > 1:
        status, explanation, highlights = _quantity_sum(cards)
        facts = highlights + facts
    elif request.intent == "compare":
        status, explanation, highlights = _comparison(cards, request)
        facts = highlights + facts
    elif request.intent in ("quantity_ratio", "quantity_difference"):
        status, explanation, highlights = _quantity_comparison(
            cards, difference=request.intent == "quantity_difference"
        )
        facts = highlights + facts
    elif request.intent == "explain_total":
        calculations = [fact for card in cards if (fact := _total_breakdown(card)) is not None]
        if len(calculations) != len(cards):
            status = "insufficient_evidence"
            explanation = "Calculul totalului necesită o cantitate, un preț de vânzare pe top și un total care concordă."
        else:
            highlights = calculations
            facts = highlights + facts
            explanation = "Totalul din export concordă cu produsul dintre cantitate și prețul de vânzare pe top."
    elif field:
        missing = [row.procurement_reference for row in rows if getattr(row, field) is None]
        if missing:
            status = "insufficient_evidence"
            explanation = f"Câmpul «{LABELS[field]}» nu este documentat pentru {', '.join(missing)}."
            if field == "sale_unit_price" and all(row.quantity is None for row in rows if row.sale_unit_price is None):
                explanation += " Lipsește și cantitatea cumpărată. Totalul singur nu indică prețul pe top."
        elif field in ("sale_unit_price", "catalog_unit_price", "quantity") and any(
            row.unit != "top" for row in rows
        ):
            status, explanation = "needs_clarification", "Selectează fișe cu unitatea de măsură «top»."
        elif field != "quantity" and any(row.currency != "RON" for row in rows):
            status, explanation = "needs_clarification", "Selectează fișe cu valori în RON."
        else:
            highlights = [fact for fact in facts if fact.id.endswith(f".{field}")]
    elif not facts:
        status = "insufficient_evidence"
        explanation = "Fișele recuperate nu conțin valori cu dovezi suficiente."

    if status == "needs_clarification":
        return Answer(status, explanation)

    if status == "ok" and select_facts is not None and request.intent in ("lookup", "compare"):
        candidates = tuple(
            fact for fact in facts
            if request.intent != "compare" or not fact.id.endswith(".catalog_unit_price")
        )
        by_id = {fact.id: fact for fact in candidates}
        try:
            selected = select_facts(question, candidates)
            if not isinstance(selected, (list, tuple)) or not 1 <= len(selected) <= 3:
                raise ValueError("Selecția modelului trebuie să conțină între unu și trei ID-uri.")
            if any(not isinstance(item, str) or item not in by_id for item in selected):
                raise ValueError("Modelul a returnat un ID de fapt necunoscut.")
            if len(set(selected)) != len(selected):
                raise ValueError("Modelul a returnat ID-uri duplicate.")
            highlighted_ids = dict.fromkeys([*(fact.id for fact in highlights), *selected])
            highlights = [by_id[fact_id] for fact_id in highlighted_ids]
            facts_by_id = {fact.id: fact for fact in facts}
            ordered = dict.fromkeys([*highlighted_ids, *facts_by_id])
            facts = [facts_by_id[fact_id] for fact_id in ordered]
        except (RuntimeError, ValueError, OSError):
            status = "model_unavailable"
            explanation += " Sinteza modelului este indisponibilă. Sunt afișate rezultatele verificate local."

    cited = {source_id for fact in facts for source_id in fact.evidence_ids}
    return Answer(
        status,
        explanation,
        rows,
        tuple(facts),
        tuple(source for source in evidence if source.id in cited),
        tuple(highlights),
    )
