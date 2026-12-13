"""Find the A4 cards that a Romanian question is about."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import json
from math import log
from pathlib import Path
import re

from .authorities import normalize
from .question import EXCLUDED, REFERENCE, _product_spec


DEFAULT_CARDS = tuple(Path(__file__).with_name("tests") / name
                      for name in ("a4_pilot.jsonl", "a4_export_only.jsonl"))
FILTER_FIELDS = ("paper_size", "grammage_gsm", "sheets_per_ream", "currency", "unit")


@dataclass(frozen=True)
class Hit:
    id: str
    score: float
    evidence: tuple[Mapping, ...]
    record: Mapping  # unchanged, ready for answer_question


@dataclass(frozen=True)
class Retrieval:
    hits: tuple[Hit, ...]
    filters: Mapping[str, str | int]  # what was applied


def load_cards(*paths: Path) -> list[dict]:
    return [json.loads(line) for path in paths or DEFAULT_CARDS
            for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]


def _stem(word: str) -> str:
    # shortcut: strips common Romanian endings only; use a real stemmer if recall on the larger corpus is poor.
    base = re.sub(r"(?:ului|ilor|lor|ul|le)$", "", word) if len(word) > 4 else word
    return base.rstrip("aeiu") if len(base.rstrip("aeiu")) >= 3 else base


# Words that shape the question (what to compute) and do not describe the purchase.
STOPWORDS = {_stem(word) for word in """
    acea acel aceasta acest aceste achizitie achizitii achizitionat adica aduna afara afisa ai al ale am ambele anul
    arata atribuire atribuit atribuite au avea avut bani ca calcul cand cantitate care cat cata cate cati caut ce cea cei cel
    cele cheltuit cine coala coli comandat compara comparatie cost costa costat cu cum cumparat da datele de decat
    desi detalii diferenta difera din dintre doar doua dupa economisesc economisit egal era este exceptand exceptia
    exclude explica fara fata fiecare file fisa fise foi format fost gramaj grame gsm ieftin ignora impreuna in
    inainte informatii insumeaza intre la lei luna mai mare maxim mic minim mult numar nu ori pe pentru peste
    platit pret preturi publicat putin raport ron rezumat sa sau scump se si spune sub suma sunt toate top
    topuri total totaluri toti trei trim trimestrul un unde unitar unitate valoare vanzare vreau
""".split()}


def _terms(text: str) -> set[str]:
    """Words only: numbers, formats and references are handled separately."""
    words = (_stem(word) for word in re.findall(r"[a-z0-9]+", normalize(text)) if word.isalpha() and len(word) > 1)
    return {word for word in words if word not in STOPWORDS}


def _lexical(question: str, records: Sequence[Mapping]) -> list[tuple[float, Mapping]]:
    query = _terms(question)
    if not query:
        return [(0.0, record) for record in records]  # nothing to narrow by
    cards = [_terms(f"{record.get('title') or ''} {record.get('authority_name') or ''}") for record in records]
    weight = {term: log((len(cards) + 1) / (sum(term in card for card in cards) + 1)) + 1 for term in query}
    total = sum(weight.values())
    scored = [(sum(weight[term] for term in query & card) / total, record) for card, record in zip(cards, records)]
    return [(score, record) for score, record in scored if score]


def _question_filters(words: str) -> dict:
    """Only what the question states. Unclear requests are left for answer_question to clarify."""
    try:
        spec = _product_spec(words)
    except ValueError:
        spec = (None, None, None)
    found = dict(zip(FILTER_FIELDS, spec))
    if re.search(r"\b(?:lei|ron)\b", words):
        found["currency"] = "RON"
    if re.search(r"\b(?:pe|per|un) top\b|/top\b", words):
        found["unit"] = "top"
    return {field: value for field, value in found.items() if value is not None}


def _contradicts(record: Mapping, filters: Mapping) -> bool:
    """A card is dropped only for a different documented value. Unknown stays unknown."""
    documented = {field for item in record.get("evidence", ()) for field in item.get("fields", ())}
    for field, wanted in filters.items():
        value = record.get(field)
        if field in documented and value is not None:
            if (value.upper() != str(wanted).upper() if isinstance(value, str) else value != wanted):
                return True
    return False


def retrieve(
    question: str, filters: Mapping | None = None, *,
    records: Sequence[Mapping] | None = None, limit: int | None = None,
) -> Retrieval:
    """Exact DA references win; otherwise rank cards by the words shared with title and buyer."""
    if limit is not None and limit < 1:
        raise ValueError("limit trebuie să fie cel puțin 1.")
    if unknown := set(filters or ()) - set(FILTER_FIELDS):
        raise ValueError(f"Filtre necunoscute: {', '.join(sorted(unknown))}.")
    records = load_cards() if records is None else records
    for record in records:
        if not isinstance(record, Mapping) or not isinstance(record.get("procurement_reference"), str):
            raise ValueError("Fiecare fișă trebuie să conțină o referință DA.")
    if not question.strip():
        return Retrieval((), {})

    words = normalize(question)
    applied = {**_question_filters(words), **(filters or {})}
    excluded = {"DA" + n for part in EXCLUDED.findall(words) for n in REFERENCE.findall(part)}
    wanted = {"DA" + n for n in REFERENCE.findall(EXCLUDED.sub(" ", words))}
    records = [r for r in records
               if r["procurement_reference"] not in excluded and not _contradicts(r, applied)]
    if wanted:
        scored = [(1.0, r) for r in records if r["procurement_reference"] in wanted]
    else:
        scored = _lexical(EXCLUDED.sub(" ", words), records)
    scored.sort(key=lambda pair: (-pair[0], pair[1]["procurement_reference"]))
    return Retrieval(tuple(
        Hit(record["procurement_reference"], round(score, 4), tuple(record.get("evidence", ())), record)
        for score, record in scored[:limit]
    ), applied)
