"""Terminal smoke test for answer synthesis."""

import argparse
import json
import os
from pathlib import Path

from .answer import answer_question
from .openai_selector import OpenAIFactSelector


def main() -> None:
    parser = argparse.ArgumentParser(description="Verifică răspunsul RAG pe fișe A4 deja selectate.")
    parser.add_argument("question")
    parser.add_argument("--cards", type=Path, required=True, help="Fișe recuperate, în format JSONL.")
    parser.add_argument("--da", action="append", type=str.upper, help="Selectează explicit o fișă. Opțiune repetabilă.")
    parser.add_argument(
        "--intent",
        choices=("auto", "lookup", "unit_price", "catalog_price", "total", "quantity", "compare"),
        default="auto",
    )
    parser.add_argument("--openai", action="store_true", help="Folosește OPENAI_API_KEY și OPENAI_MODEL.")
    args = parser.parse_args()

    try:
        records = [json.loads(line) for line in args.cards.read_text(encoding="utf-8").splitlines() if line.strip()]
        if args.da:
            by_da = {card["procurement_reference"] for card in records}
            records = (
                [card for card in records if card["procurement_reference"] in args.da]
                if by_da.issuperset(args.da)
                else []
            )

        selector = None
        if args.openai:
            api_key, model = os.getenv("OPENAI_API_KEY"), os.getenv("OPENAI_MODEL")
            if not api_key or not model:
                parser.error("--openai necesită OPENAI_API_KEY și OPENAI_MODEL.")
            selector = OpenAIFactSelector(api_key=api_key, model=model)

        answer = answer_question(args.question, records, intent=args.intent, select_facts=selector)
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.error(str(error))

    print(f"[{answer.status}] {answer.explanation}")
    for fact in dict.fromkeys((*answer.highlights, *answer.facts)):
        print(f"- {fact.text} [{', '.join(fact.evidence_ids)}]")
    if answer.evidence:
        print("\nSurse")
        for source in answer.evidence:
            print(f"- [{source.id}] {source.url}")


if __name__ == "__main__":
    main()
