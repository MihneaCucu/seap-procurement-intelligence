"""Evaluate the whole assistant, search then answer, on a fixed question set.

Every case goes through rag.pipeline.ask, the same call the Streamlit screen makes.
For each question the report keeps the expected result, the result received and why
it was accepted or rejected.

    python -m rag.evaluate              # fixed test set -> rag/eval/results-test.md and .json
    python -m rag.evaluate --set dev    # development questions, for trying changes
"""

import argparse
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import subprocess
import sys

from .answer import Answer, FactSelector
from .ollama_selector import DEFAULT_MODEL, OllamaFactSelector
from .pipeline import Result, ask
from .retrieve import DEFAULT_CARDS, load_cards


EVAL_DIR = Path(__file__).with_name("eval")
TOP_K = 3
KIND_LABELS = {
    "search": "Căutare",
    "numeric": "Numerică",
    "refusal": "Dovezi insuficiente",
    "integration": "Eroare de integrare",
}
# The plan's acceptance targets: (minimum passes, out of).
TARGETS = {"search": (5, 6), "numeric": (3, 3), "refusal": (3, 3), "integration": (3, 3)}


@dataclass(frozen=True)
class Outcome:
    case: Mapping
    passed: bool
    expected: str
    received: str
    reason: str
    top1: bool | None = None  # search only: a relevant card ranked first


# --- Simulated model failures for the integration cases ---------------------------------

def _model_down(question, facts):
    raise ConnectionError("API indisponibil (simulat)")


def _unknown_id(question, facts):
    return ["DA99999999.sicap"]


def _wrong_number(question, facts):
    return ["Diferența este de 0,50 RON/top."]


BROKEN_MODELS: dict[str, FactSelector] = {
    "down": _model_down, "unknown_id": _unknown_id, "wrong_number": _wrong_number,
}
MODEL_LABELS = {
    "down": "API-ul nu răspunde",
    "unknown_id": "modelul citează o sursă inexistentă",
    "wrong_number": "modelul returnează o cifră greșită",
}


# --- Checks ------------------------------------------------------------------------------

def _rows_ok(answer: Answer, expected: Mapping) -> list[str]:
    rows = {row.procurement_reference: row for row in answer.rows}
    problems = []
    for reference, fields in expected.items():
        row = rows.get(reference)
        if row is None:
            problems.append(f"lipsește rândul {reference}")
            continue
        for field, value in fields.items():
            if getattr(row, field) != Decimal(value):
                problems.append(f"{reference}.{field} = {getattr(row, field)}, așteptat {value}")
    return problems


def _hits(result: Result) -> list[str]:
    return [hit.id for hit in result.retrieval.hits]


def check_search(case: Mapping, result: Result) -> Outcome:
    hits, relevant = _hits(result), case["relevant"]
    top = hits[:TOP_K]
    received = ", ".join(f"{i}. {ref}" for i, ref in enumerate(top, 1)) or "nicio fișă"
    if len(hits) > TOP_K:
        received += f" (+{len(hits) - TOP_K})"
    if not relevant:
        return Outcome(case, not hits, "nicio fișă", received,
                       "corect: nicio fișă" if not hits else f"a returnat {len(hits)} fișe nepotrivite")
    found = [ref for ref in relevant if ref in top]
    passed = len(found) == len(relevant) if case.get("need_all") else bool(found)
    want = (" și ".join(relevant) + " (ambele)") if case.get("need_all") else " sau ".join(relevant)
    extra = [ref for ref in hits if ref not in relevant]
    if passed:
        reason = "găsit în top 3" + (f"; returnează și {', '.join(extra)}" if extra else "")
    else:
        missing = [ref for ref in relevant if ref not in top]
        reason = f"lipsește din top 3: {', '.join(missing)}"
    return Outcome(case, passed, f"{want} în top {TOP_K}", received, reason, top1=bool(hits) and hits[0] in relevant)


def check_numeric(case: Mapping, result: Result) -> Outcome:
    answer = result.answer
    problems = [] if answer.status == "ok" else [f"stare {answer.status}"]
    problems += _rows_ok(answer, case["rows"])
    rows = {row.procurement_reference: row for row in answer.rows}
    for reference in case["rows"]:
        row = rows.get(reference)
        if row is None:
            continue
        if row.currency != case["currency"]:
            problems.append(f"monedă {row.currency}")
        if "unit" in case and row.unit != case["unit"]:
            problems.append(f"unitate {row.unit}")
    sources = {evidence.id for evidence in answer.evidence}
    cited = {source for fact in answer.highlights for source in fact.evidence_ids}
    for source in case["sources"]:
        if source not in sources:
            problems.append(f"sursa {source} lipsește")
        elif source not in cited:
            problems.append(f"sursa {source} nu e citată în răspuns")
    lead = answer.highlights[0].text if answer.highlights else ""
    if "text" in case and case["text"] not in lead:
        problems.append(f"răspunsul nu conține {case['text']}")

    unit = f"/{case['unit']}" if "unit" in case else ""
    expected = "; ".join(f"{ref} {field} = {value} {case['currency']}{unit}"
                         for ref, fields in case["rows"].items() for field, value in fields.items())
    if "text" in case:
        expected += f"; diferență {case['text']}"
    expected += f" · sursă {', '.join(case['sources'])}"
    received = f"[{answer.status}] {lead or answer.explanation}"
    return Outcome(case, not problems, expected, received,
                   "; ".join(problems) or "valoare, unitate și sursă corecte")


def check_refusal(case: Mapping, result: Result) -> Outcome:
    answer = result.answer
    problems = []
    if answer.status not in case["status"]:
        problems.append(f"stare {answer.status}")
    if not any(word.lower() in answer.explanation.lower() for word in case["reason"]):
        problems.append("motivul nu numește informația cerută")
    problems += _rows_ok(answer, case.get("rows", {}))
    expected = f"{' / '.join(case['status'])}, motiv despre {' / '.join(case['reason'])}"
    return Outcome(case, not problems, expected, f"[{answer.status}] {answer.explanation}",
                   "; ".join(problems) or "stare și motiv corecte")


def check_integration(case: Mapping, result: Result, local: Result) -> Outcome:
    answer = result.answer
    problems = [] if answer.status == "model_unavailable" else [f"stare {answer.status}"]
    if answer.rows != local.answer.rows:
        problems.append("tabelul diferă de cel calculat local")
    if answer.evidence != local.answer.evidence:
        problems.append("sursele diferă de cele verificate local")
    return Outcome(case, not problems, "model_unavailable; tabel și surse identice cu răspunsul local",
                   f"[{answer.status}] {len(answer.rows)} rânduri, {len(answer.evidence)} surse",
                   "; ".join(problems) or f"{MODEL_LABELS[case['model']]}: tabelul și sursele rămân corecte")


# --- Run -----------------------------------------------------------------------------------

def load_cases(name: str) -> list[dict]:
    path = EVAL_DIR / f"{name}.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def run_case(case: Mapping, records: list[dict], selector: FactSelector | None = None) -> Outcome:
    if case["kind"] == "integration":
        local = ask(case["question"], records=records)
        return check_integration(case, ask(case["question"], records=records,
                                           select_facts=BROKEN_MODELS[case["model"]]), local)
    result = ask(case["question"], records=records, select_facts=selector)
    check = {"search": check_search, "numeric": check_numeric, "refusal": check_refusal}[case["kind"]]
    return check(case, result)


def evaluate(cases: list[Mapping], records: list[dict] | None = None,
             selector: FactSelector | None = None) -> list[Outcome]:
    records = load_cards() if records is None else records
    return [run_case(case, records, selector) for case in cases]


def summary(outcomes: list[Outcome]) -> list[dict]:
    lines = []
    for kind, label in KIND_LABELS.items():
        group = [o for o in outcomes if o.case["kind"] == kind]
        if not group:
            continue
        passed = sum(o.passed for o in group)
        line = {"kind": kind, "label": label, "passed": passed, "total": len(group)}
        if kind in TARGETS and len(group) == TARGETS[kind][1]:
            line["target"] = TARGETS[kind][0]
            line["met"] = passed >= TARGETS[kind][0]
        if kind == "search":
            line["top1"] = sum(bool(o.top1) for o in group if o.top1 is not None)
        lines.append(line)
    return lines


def _corpus_version() -> str:
    digest = hashlib.sha256(b"".join(path.read_bytes() for path in DEFAULT_CARDS)).hexdigest()[:12]
    return f"{len(load_cards())} fișe ({', '.join(p.name for p in DEFAULT_CARDS)}), sha256 {digest}"


def _commit() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                              cwd=Path(__file__).parent, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "necunoscut"


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def report(name: str, outcomes: list[Outcome], model: str) -> str:
    lines = [
        f"# Evaluare RAG · setul `{name}`",
        "",
        f"- Data: {date.today().isoformat()} · commit `{_commit()}`",
        f"- Corpus: {_corpus_version()}",
        "- Căutare: lexicală (`rag/retrieve.py`), fără embeddings",
        f"- Model: {model}",
        "",
        "| Tip | Rezultat | Țintă |",
        "| --- | ---: | --- |",
    ]
    for line in summary(outcomes):
        target = f"≥ {line['target']}/{line['total']} · {'atinsă' if line['met'] else 'NEATINSĂ'}" \
            if "target" in line else "—"
        result = f"{line['passed']}/{line['total']}"
        if "top1" in line:
            result += f" (pe locul 1: {line['top1']}/{line['total']})"
        lines.append(f"| {line['label']} | {result} | {target} |")
    lines += ["", "| ID | Întrebare | Așteptat | Primit | ✓ | Motiv |", "| --- | --- | --- | --- | :---: | --- |"]
    for o in outcomes:
        lines.append("| " + " | ".join(_cell(text) for text in (
            o.case["id"], o.case["question"], o.expected, o.received, "✅" if o.passed else "❌", o.reason)) + " |")
    if name == "test":
        lines += ["", "Corpusul are doar 3 fișe, deci „în top 3” este o condiție slabă. De aceea raportăm și "
                  "câte căutări pun fișa corectă pe locul 1 și ce fișe nepotrivite mai sunt returnate."]
    return "\n".join(lines) + "\n"


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Evaluează asistentul A4 pe un set fix de întrebări.")
    parser.add_argument("--set", choices=("test", "dev"), default="test", dest="name")
    parser.add_argument("--ollama", nargs="?", const=DEFAULT_MODEL, metavar="MODEL",
                        help="Rulează și cu modelul local. Implicit: fără model.")
    args = parser.parse_args()

    selector = OllamaFactSelector(model=args.ollama) if args.ollama else None
    outcomes = evaluate(load_cases(args.name), selector=selector)
    model = f"Ollama `{args.ollama}`" if args.ollama else "fără model (răspuns calculat local)"

    markdown = report(args.name, outcomes, model)
    (EVAL_DIR / f"results-{args.name}.md").write_text(markdown, encoding="utf-8")
    (EVAL_DIR / f"results-{args.name}.json").write_text(json.dumps({
        "set": args.name, "model": model, "corpus": _corpus_version(), "commit": _commit(),
        "summary": summary(outcomes),
        "cases": [{"id": o.case["id"], "kind": o.case["kind"], "question": o.case["question"],
                   "passed": o.passed, "expected": o.expected, "received": o.received, "reason": o.reason}
                  for o in outcomes],
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(markdown)


if __name__ == "__main__":
    main()
