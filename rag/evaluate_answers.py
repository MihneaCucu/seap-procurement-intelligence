"""Check the answer layer on preselected A4 cards, independently of selector ranking."""

import argparse
import json
from pathlib import Path

from .answer import Answer, FactSelector, answer_question
from .benchmark_local import Case, SUITES
from .ollama_selector import DEFAULT_MODEL, OllamaFactSelector
from .question import interpret


# Independent expectations for the pilot. Both quantity questions use the same
# selector ID, but the answer must distinguish an absolute difference from a ratio.
A, B = "DA40892403.sicap", "DA40953191.sicap"
EXPECTED = {
    "DA40892403.sale_unit_price": ("DA40892403 — preț de vânzare 11,95 RON/top.", {A}),
    "DA40953191.sale_unit_price": ("DA40953191 — preț de vânzare 12,20 RON/top.", {B}),
    "DA40892403.catalog_unit_price": ("DA40892403 — preț de catalog 12,20 RON/top.", {A}),
    "DA40892403.quantity": ("DA40892403 — cantitate oferită 2000 top.", {A}),
    "DA40953191.quantity": ("DA40953191 — cantitate oferită 25 top.", {B}),
    "DA40892403.amount_total": ("DA40892403 — valoare totală 23900 RON.", {"DA40892403.export"}),
    "DA40953191.amount_total": ("DA40953191 — valoare totală 305 RON.", {"DA40953191.export"}),
    "DA40737840.amount_total": ("DA40737840 — valoare totală 800,50 RON.", {"DA40737840.export"}),
    "comparison.DA40892403.total": ("DA40892403 — 2000 top × 11,95 RON/top = 23900 RON.", {A, "DA40892403.export"}),
    "comparison.DA40953191.total": ("DA40953191 — 25 top × 12,20 RON/top = 305 RON.", {B, "DA40953191.export"}),
    "comparison.unit_price": (
        "DA40892403 are cel mai mic preț de vânzare afișat, cu 0,25 RON/top mai puțin decât DA40953191.", {A, B}
    ),
    "comparison.quantity": ("DA40892403 a avut o cantitate de 80 de ori mai mare decât DA40953191.", {A, B}),
    "quantity_difference": ("Diferența dintre DA40892403 și DA40953191 este de 1975 topuri.", {A, B}),
}
SICAP = "https://www.e-licitatie.ro/pub/direct-acquisition/view/"
EXPORT = "https://data.gov.ro/dataset/e8d22de4-f8ce-4b42-8561-98d2481ddef9/resource/57dc5b3c-137e-4566-ac7f-ab0fa5f38280"
LOCATIONS = {
    A: (SICAP + "122694841", None, None),
    B: (SICAP + "122760109", None, None),
    "DA40892403.export": (EXPORT, "Sheet1", 148536),
    "DA40953191.export": (EXPORT, "Sheet1", 570117),
    "DA40737840.export": (EXPORT, "Sheet1", 2394),
}


def check_answer(case: Case, answer: Answer) -> list[str]:
    errors = []
    if answer.status != "ok":
        errors.append(answer.status)
    if not answer.highlights:
        return [*errors, "missing highlight"]
    lead = answer.highlights[0]
    text, sources = EXPECTED[case.answer_key or case.expected]
    if lead.id != case.expected or lead.text != text:
        errors.append("incorrect answer")
    if set(lead.evidence_ids) != sources:
        errors.append("incorrect citations")
    locations = {e.id: (e.url, e.source_sheet, e.source_row_number) for e in answer.evidence}
    for source in sorted(sources):
        if locations.get(source) != LOCATIONS[source]:
            errors.append(f"incorrect source location for {source}")
    return errors


def evaluate(selector: FactSelector | None = None) -> list[dict]:
    fixtures = Path(__file__).with_name("tests")
    pair = [json.loads(line) for line in (fixtures / "a4_pilot.jsonl").read_text(encoding="utf-8").splitlines()]
    partial = json.loads((fixtures / "a4_export_only.jsonl").read_text(encoding="utf-8"))
    results = []
    for suite, cases in SUITES.items():
        for case in cases:
            # Mirror --demo. No expected answer is used to select the input cards.
            cards = [*pair, partial] if interpret(case.question, "auto").references else pair
            calls = []

            def track_selection(question, facts):
                calls.append(question)
                return selector(question, facts)

            answer = answer_question(case.question, cards, select_facts=track_selection if selector else None)
            lead = answer.highlights[0] if answer.highlights else None
            results.append({
                "suite": suite, "question": case.question, "status": answer.status,
                "expected": case.expected, "actual": lead.id if lead else None,
                "answer": lead.text if lead else answer.explanation,
                "citations": lead.evidence_ids if lead else (), "selector_calls": len(calls),
                "errors": check_answer(case, answer),
            })
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ollama", nargs="?", const=DEFAULT_MODEL, metavar="MODEL")
    parser.add_argument("--ollama-port", type=int, default=11434)
    parser.add_argument("--ollama-cpu", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    selector = None
    if args.ollama:
        selector = OllamaFactSelector(model=args.ollama, port=args.ollama_port, timeout=60, cpu_only=args.ollama_cpu)
    results = evaluate(selector)
    failures = [r for r in results if r["errors"]]
    for failure in failures:
        print(failure["question"], failure["errors"])
    for suite in SUITES:
        cases = [r for r in results if r["suite"] == suite]
        print(f"{suite}: {sum(not r['errors'] for r in cases)}/{len(cases)}")
    print("Selector calls:", sum(r["selector_calls"] for r in results))
    if args.output:
        report = {"scope": "answer_question on preselected A4 cards", "model": args.ollama, "cases": results}
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if failures:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
