"""Paired offline/local-model regression checks on the three public A4 cards."""

import argparse
from collections import Counter
from dataclasses import dataclass
import json
import os
import re
from statistics import median
from time import perf_counter

from .generation import Generator, OllamaGenerator
from .ollama_selector import DEFAULT_MODEL
from .pipeline import ask


@dataclass(frozen=True)
class Case:
    question: str
    fact: str
    expected: tuple[str, ...]
    citations: tuple[str, ...]
    status: str = "ok"


PRICES = ("DA40892403.sicap", "DA40953191.sicap")
TOTALS = ("DA40892403.export", "DA40953191.export")
LOW = ("DA40892403", "0,25 RON/top", "DA40953191")
HIGH = ("DA40953191", "0,25 RON/top", "DA40892403")
CASES = (
    Case("Care a avut prețul mai mic pe top între DA40892403 și DA40953191?", "comparison.unit_price", LOW, PRICES),
    Case("Unde a fost mai ieftin pe top, la Târgoviște sau în Gorj?", "comparison.unit_price", LOW, PRICES),
    Case("Care a avut prețul mai mare pe top între DA40892403 și DA40953191?", "comparison.unit_price", HIGH, PRICES),
    Case("De ce este totalul din Târgoviște mai mare decât în Gorj?", "comparison.unit_price", LOW, PRICES),
    Case("Ce total apare în export pentru DA40737840?", "DA40737840.amount_total",
         ("DA40737840", "800,50 RON"), ("DA40737840.export",)),
    Case("Care e prețul de catalog pentru DA40892403?", "DA40892403.catalog_unit_price",
         ("DA40892403", "catalog", "12,20 RON/top"), (PRICES[0],)),
    Case("Câte topuri a cumpărat DGASPC Gorj?", "DA40953191.quantity",
         ("DA40953191", "oferită", "25"), (PRICES[1],)),
    Case("Cât costă un top la Târgoviște?", "DA40892403.sale_unit_price",
         ("DA40892403", "vânzare", "11,95 RON/top"), (PRICES[0],)),
    Case("Cât au costat împreună DA40892403 și DA40953191?", "comparison.spend_sum", ("24205 RON",), TOTALS),
    Case("Care este prețul mediu ponderat pe top pentru DA40892403 și DA40953191?", "comparison.weighted_price",
         ("24205 RON", "2025 topuri", "11,95 RON/top"), PRICES + TOTALS),
    Case("Cât a costat DA40737840 pe top?", "", ("preț de vânzare",), (), "insufficient_evidence"),
    Case("Cât au costat tonerele la Brașov?", "", (), (), "no_match"),
    Case("Care este prețul pe top la DA40892403 în euro?", "", ("moned",), (), "needs_clarification"),
    Case("Câte topuri de hârtie A3 a cumpărat spitalul din Târgoviște?", "", ("A3",), (), "needs_clarification"),
)


def _ordered(text: str, terms: tuple[str, ...]) -> bool:
    for term in terms:
        match = re.search(r"(?<!\d)" + re.escape(term) + r"(?!\d)", text, re.IGNORECASE)
        if not match:
            return False
        text = text[match.end():]
    return True


def evaluate_case(case: Case, generator: Generator) -> dict:
    start = perf_counter()
    local = ask(case.question)
    middle = perf_counter()
    result = ask(case.question, generate=generator)
    end = perf_counter()
    answer, gen = result.answer, result.generation
    issues = []
    if answer != local.answer or result.retrieval != local.retrieval:
        issues.append("baseline changed")
    if answer.status != case.status:
        issues.append("wrong answer status")
    lead = answer.highlights[0] if answer.highlights else None
    if (lead.id if lead else "") != case.fact:
        issues.append("wrong fact")
    if not _ordered(lead.text if lead else answer.explanation, case.expected):
        issues.append("wrong local value or reason")
    if set(lead.evidence_ids if lead else ()) != set(case.citations):
        issues.append("wrong local citations")
    if not set(case.citations).issubset(e.id for e in answer.evidence):
        issues.append("missing evidence")
    eligible = bool(case.fact and case.fact not in ("comparison.spend_sum", "comparison.weighted_price"))
    if not eligible and gen.status != ("skipped" if not case.fact else "unsupported"):
        issues.append("unexpected model path")
    if eligible and gen.status in ("skipped", "unsupported"):
        issues.append("unexpected bypass")
    if gen.status == "generated":
        if not _ordered(gen.text, case.expected) or gen.fact_id != case.fact:
            issues.append("wrong generated value")
        if set(gen.evidence_ids) != set(case.citations):
            issues.append("wrong generated citations")
        if case.fact == "comparison.unit_price":
            direction = "mai mic" if case.expected == LOW else "mai mare"
            if direction not in gen.text or not gen.explanation_expected:
                issues.append("wrong comparison")
    if gen.explanation:
        if not _ordered(gen.explanation, ("DA40892403", "mai mare", "DA40953191", "80 de ori mai mare")):
            issues.append("wrong volume explanation")
        if set(gen.explanation_sources) != set(PRICES + TOTALS):
            issues.append("wrong explanation citations")
    return dict(question=case.question, status=answer.status, eligible=eligible, generation=gen.status,
                text=gen.text, sources=gen.evidence_ids, explanation=gen.explanation,
                explanation_sources=gen.explanation_sources, issues=issues,
                local_ms=round((middle-start)*1000, 2), model_path_ms=round((end-middle)*1000, 2))


def evaluate(generator: Generator) -> dict:
    rows = [evaluate_case(case, generator) for case in CASES]
    active = [r for r in rows if r["eligible"]]
    return {
        "cases": len(rows), "eligible": len(active), "statuses": dict(Counter(r["generation"] for r in rows)),
        "explanations": sum(bool(r["explanation"]) for r in rows),
        "comparison_cases": sum(c.fact == "comparison.unit_price" for c in CASES),
        "cases_with_issues": sum(bool(r["issues"]) for r in rows),
        "first_model_path_ms": active[0]["model_path_ms"],
        "subsequent_model_path_median_ms": median(r["model_path_ms"] for r in active[1:]),
        "subsequent_local_median_ms": median(r["local_ms"] for r in active[1:]),
        "results": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default=os.getenv("SEAP_OLLAMA_MODEL", DEFAULT_MODEL))
    parser.add_argument("--port", type=int, default=int(os.getenv("SEAP_OLLAMA_PORT", "11434")))
    args = parser.parse_args()
    report = evaluate(OllamaGenerator(model=args.model, port=args.port))
    print(json.dumps({"model": args.model, **report}, indent=2, ensure_ascii=False))
    if report["cases_with_issues"] or not report["results"][0]["explanation"] or "unavailable" in report["statuses"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
