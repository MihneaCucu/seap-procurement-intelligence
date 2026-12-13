"""One call from a question to a verified answer: retrieve the cards, then answer from them."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from .answer import Answer, FactSelector, answer_question
from .retrieve import Retrieval, retrieve


@dataclass(frozen=True)
class Result:
    question: str
    retrieval: Retrieval
    answer: Answer


def ask(
    question: str,
    *,
    records: Sequence[Mapping] | None = None,
    select_facts: FactSelector | None = None,
    limit: int | None = None,
) -> Result:
    """The app and the evaluation both call this, so they always see the same answer."""
    retrieval = retrieve(question, records=records, limit=limit)
    answer = answer_question(question, [hit.record for hit in retrieval.hits], select_facts=select_facts)
    return Result(question, retrieval, answer)
