"""One call from a question to a verified answer: retrieve the cards, then answer from them."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from .answer import Answer, FactSelector, answer_question
from .generation import Generation, Generator, generate_lead
from .retrieve import Retrieval, retrieve


@dataclass(frozen=True)
class Result:
    question: str
    retrieval: Retrieval
    answer: Answer
    generation: Generation | None = None


def ask(
    question: str,
    *,
    records: Sequence[Mapping] | None = None,
    select_facts: FactSelector | None = None,
    generate: Generator | None = None,
    limit: int | None = None,
) -> Result:
    """The app and the evaluation both call this, so they always see the same answer."""
    if generate is not None and select_facts is not None:
        raise ValueError("Alege generarea sau ordonarea faptelor.")
    retrieval = retrieve(question, records=records, limit=limit)
    answer = answer_question(question, [hit.record for hit in retrieval.hits], select_facts=select_facts)
    generation = generate_lead(question, answer, generate) if generate is not None else None
    return Result(question, retrieval, answer, generation)
