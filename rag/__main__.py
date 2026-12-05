"""Terminal smoke test for answer synthesis."""

import argparse
from dataclasses import asdict
from decimal import Decimal
import json
import os
from pathlib import Path

from .answer import answer_question
from .ollama_selector import DEFAULT_MODEL, OllamaFactSelector
from .openai_selector import OpenAIFactSelector
from .question import interpret


def _json_value(value: object) -> str | list[str]:
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, frozenset):
        return sorted(value)
    raise TypeError(f"Tip neserializabil: {type(value).__name__}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Verifică răspunsul RAG pe fișe A4 deja selectate.")
    parser.add_argument("question")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--cards", type=Path, help="Fișe recuperate, în format JSONL.")
    source.add_argument("--demo", action="store_true", help="Folosește fișele A4 verificate incluse în proiect.")
    parser.add_argument("--da", action="append", type=str.upper, help="Selectează explicit o fișă. Opțiune repetabilă.")
    parser.add_argument(
        "--intent",
        choices=("auto", "lookup", "unit_price", "catalog_price", "total", "explain_total", "quantity", "compare"),
        default="auto",
    )
    provider = parser.add_mutually_exclusive_group()
    provider.add_argument("--ollama", nargs="?", const=DEFAULT_MODEL, metavar="MODEL", help="Activează modelul local.")
    provider.add_argument("--openai", action="store_true", help="Folosește OPENAI_API_KEY și OPENAI_MODEL.")
    parser.add_argument("--ollama-port", type=int, default=11434, help="Portul serverului local Ollama.")
    parser.add_argument("--ollama-cpu", action="store_true", help="Rulează modelul local pe CPU.")
    parser.add_argument("--json", action="store_true", help="Afișează contractul de răspuns în format JSON.")
    args = parser.parse_args()

    try:
        demo_dir = Path(__file__).with_name("tests")
        if args.demo:
            paths = [demo_dir / "a4_pilot.jsonl"]
            if args.da or interpret(args.question, args.intent).references:
                paths.append(demo_dir / "a4_export_only.jsonl")
        else:
            paths = [args.cards]
        records = [
            json.loads(line)
            for path in paths
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        if args.da:
            by_da = {card["procurement_reference"] for card in records}
            records = (
                [card for card in records if card["procurement_reference"] in args.da]
                if by_da.issuperset(args.da)
                else []
            )

        selector = None
        if args.ollama:
            selector = OllamaFactSelector(model=args.ollama, port=args.ollama_port, cpu_only=args.ollama_cpu)
        elif args.openai:
            api_key, model = os.getenv("OPENAI_API_KEY"), os.getenv("OPENAI_MODEL")
            if not api_key or not model:
                parser.error("--openai necesită OPENAI_API_KEY și OPENAI_MODEL.")
            selector = OpenAIFactSelector(api_key=api_key, model=model)

        answer = answer_question(args.question, records, intent=args.intent, select_facts=selector)
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.error(str(error))

    if args.json:
        print(json.dumps(asdict(answer), default=_json_value, ensure_ascii=False))
        return

    print(f"[{answer.status}] {answer.explanation}")
    for fact in dict.fromkeys((*answer.highlights, *answer.facts)):
        print(f"- {fact.text} [{', '.join(fact.evidence_ids)}]")
    if answer.evidence:
        print("\nSurse")
        for source in answer.evidence:
            print(f"- [{source.id}] {source.url}")


if __name__ == "__main__":
    main()
