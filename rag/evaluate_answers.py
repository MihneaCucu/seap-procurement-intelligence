"""Check the answer layer on preselected A4 cards, independently of selector ranking."""

import argparse
from decimal import Decimal
import json
from pathlib import Path

from .answer import Answer, FactSelector, PriceRow, answer_question
from .benchmark_local import Case, SUITES
from .ollama_selector import DEFAULT_MODEL, OllamaFactSelector
from .question import interpret


# Expected text, citations and locations are independent of the runtime formatter.
A, B = "DA40892403.sicap", "DA40953191.sicap"
EXPECTED = {
    "DA40892403.sale_unit_price": ("DA40892403 — preț de vânzare 11,95 RON/top.", {A}),
    "DA40953191.sale_unit_price": ("DA40953191 — preț de vânzare 12,20 RON/top.", {B}),
    "DA40892403.catalog_unit_price": ("DA40892403 — preț de catalog 12,20 RON/top.", {A}),
    "DA40953191.catalog_unit_price": ("DA40953191 — preț de catalog 12,20 RON/top.", {B}),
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
    "comparison.quantity_difference": ("Diferența dintre DA40892403 și DA40953191 este de 1975 topuri.", {A, B}),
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


# Independent of the input cards, including explicit nulls for the incomplete record.
EXPECTED_ROWS = {
    "DA40892403": PriceRow("DA40892403", "RON", Decimal("23900"), Decimal("2000"), "top",
                           Decimal("11.95"), Decimal("12.20")),
    "DA40953191": PriceRow("DA40953191", "RON", Decimal("305"), Decimal("25"), "top",
                           Decimal("12.20"), Decimal("12.20")),
    "DA40737840": PriceRow("DA40737840", "RON", Decimal("800.50"), None, None, None, None),
}


def check_answer(case: Case, answer: Answer) -> list[str]:
    errors = []
    if answer.status != "ok":
        errors.append(answer.status)
    if not answer.highlights:
        return [*errors, "missing highlight"]
    if answer.highlights[0].id != case.expected:
        errors.append("incorrect answer")
    # Each benchmark target cites exactly the purchases that must appear in its table.
    required = {key.split(".", 1)[0] for key in EXPECTED[case.expected][1]}
    rows = {row.procurement_reference: row for row in answer.rows}
    if len(rows) != len(answer.rows) or set(rows) != required:
        errors.append("incorrect purchase rows")
    for ref in required.intersection(rows):
        if rows[ref] != EXPECTED_ROWS[ref]:
            errors.append(f"incorrect table values for {ref}")
    locations = {e.id: (e.url, e.source_sheet, e.source_row_number) for e in answer.evidence}
    if len(locations) != len(answer.evidence):
        errors.append("duplicate source ID")
    cited = set()
    for fact in dict.fromkeys((*answer.highlights, *answer.facts)):
        expected = EXPECTED.get(fact.id)
        if any(key.split(".", 1)[0] not in required for key in fact.evidence_ids):
            errors.append(f"unrelated purchase in {fact.id}")
        if expected is None or fact.text != expected[0]:
            errors.append(f"incorrect fact for {fact.id}")
        if expected is None or set(fact.evidence_ids) != expected[1] or len(fact.evidence_ids) != len(expected[1]):
            errors.append(f"incorrect citations for {fact.id}")
        cited.update(fact.evidence_ids)
        if not fact.evidence_ids or any(key not in locations for key in fact.evidence_ids):
            errors.append("unresolved citation")
    for source in sorted(cited):
        if source not in LOCATIONS or locations.get(source) != LOCATIONS[source]:
            errors.append(f"incorrect source location for {source}")
    return errors


def evaluate(selector: FactSelector | None = None, *, reverse: bool = False) -> list[dict]:
    fixtures = Path(__file__).with_name("tests")
    pair = [json.loads(line) for line in (fixtures / "a4_pilot.jsonl").read_text(encoding="utf-8").splitlines()]
    partial = json.loads((fixtures / "a4_export_only.jsonl").read_text(encoding="utf-8"))
    results = []
    for suite, cases in SUITES.items():
        for case in cases:
            # Mirror --demo. No expected answer is used to select the input cards.
            request = interpret(case.question, "auto")
            cards = [*pair, partial] if request.include_export_only else pair
            if reverse:
                cards = cards[::-1]
            calls = []

            def track_selection(question, facts):
                calls.append([])
                selected = selector(question, facts)
                if isinstance(selected, (list, tuple)):
                    calls[-1] = list(selected)
                return selected

            answer = answer_question(case.question, cards, select_facts=track_selection if selector else None)
            lead = answer.highlights[0] if answer.highlights else None
            results.append({
                "suite": suite, "question": case.question, "status": answer.status,
                "expected": case.expected, "actual": lead.id if lead else None,
                "answer": lead.text if lead else answer.explanation,
                "citations": lead.evidence_ids if lead else (), "selector_calls": len(calls),
                "order": "reversed" if reverse else "original",
                "selected": calls[0] if calls else None,
                "selector_top1": (answer.status == "ok" and calls[0][:1] == [case.expected]) if calls else None,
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
    results = []
    for reverse in (False, True):
        group = evaluate(selector, reverse=reverse)
        results.extend(group)
        for suite in SUITES:
            cases = [r for r in group if r["suite"] == suite]
            print(f"{group[0]['order']} {suite}: {sum(not r['errors'] for r in cases)}/{len(cases)}")
    failures = [r for r in results if r["errors"]]
    for failure in failures:
        print(ascii(failure["question"]), ascii(failure["errors"]))
    ranked = [r for r in results if r["selector_calls"]]
    if ranked:
        print(f"Integration check (Python-ordered facts) — selector top 1: {sum(r['selector_top1'] for r in ranked)}/{len(ranked)}")
        print("For model ranking with rotated candidates, use python3 -m rag.benchmark_local.")
    if args.output:
        report = {"scope": "answer_question on preselected A4 cards", "model": args.ollama, "cases": results}
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if failures:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
