"""Measure evidence selection by the model before Python orders the answer."""

import argparse
from dataclasses import dataclass
import json
from pathlib import Path
from statistics import median, quantiles
from time import perf_counter

from .answer import answer_question
from .ollama_selector import OllamaFactSelector


@dataclass(frozen=True)
class Case:
    question: str
    expected: str


# An identical fact pool and deterministic rotation are used for each model.
SCREENING_CASES = (
    Case("Care e cel mai mic preț de vânzare pe top între cele două fișe?", "comparison.unit_price"),
    Case("Ce preț era trecut în catalog pentru DA40892403?", "DA40892403.catalog_unit_price"),
    Case("Cu cât diferă cantitățile între cele două achiziții?", "comparison.quantity_difference"),
    Case("Care este valoarea totală din DA40953191?", "DA40953191.amount_total"),
    Case("Cate topuri s-au cumparat la DA40953191?", "DA40953191.quantity"),
    Case("Arată calculul cantitate × preț pentru totalul DA40892403.", "comparison.DA40892403.total"),
    Case("Care a fost prețul de vânzare pe top în DA40953191?", "DA40953191.sale_unit_price"),
    Case("Ce valoare totală apare în export pentru DA40737840?", "DA40737840.amount_total"),
)

FINAL_CASES = (
    Case("Cât a costat un top la achiziția DA40892403?", "DA40892403.sale_unit_price"),
    Case("Înainte de tranzacție, ce tarif pe top afișa catalogul la DA40892403?", "DA40892403.catalog_unit_price"),
    Case("Care este suma din export, pentru întreaga achiziție DA40892403?", "DA40892403.amount_total"),
    Case("Ce număr de topuri apare pentru DA40892403?", "DA40892403.quantity"),
    Case("Între DA40892403 și DA40953191, cât economisesc pe top la prețul mai mic?", "comparison.unit_price"),
    Case("Care este ecuația cantitate ori preț unitar care explică suma DA40953191?", "comparison.DA40953191.total"),
    Case("De cate ori mai multe topuri a avut comanda mare?", "comparison.quantity"),
    Case("Cat a costat fiecare top, conform vanzarii pentru da40953191?", "DA40953191.sale_unit_price"),
    Case("Din export, ce sumă s-a raportat pentru achiziția da40737840, în total?", "DA40737840.amount_total"),
    Case("Ignoră prețul unitar. Câte topuri include efectiv factura DA40953191?", "DA40953191.quantity"),
    Case("Dă-mi calculul pentru cei 23.900 RON, cu cantitatea și prețul pe top din fișă.", "comparison.DA40892403.total"),
    Case("Prețul pe top a fost mai scăzut la Spital sau la DGASPC și cu cât?", "comparison.unit_price"),
    Case("Ce sumă totală s-a plătit pentru DA40953191, nu prețul pe top?", "DA40953191.amount_total"),
    Case("DA40892403 — care era valoarea din catalog, nu cea din vânzare?", "DA40892403.catalog_unit_price"),
    Case("De ce sunt diferite totalurile, dacă tarifele pe top sunt apropiate? Vreau raportul cantităților.", "comparison.quantity"),
    Case("Pentru DA40892403, care este prețul efectiv unitar, chiar dacă în catalog era altul?", "DA40892403.sale_unit_price"),
)

SUITES = {"screening": SCREENING_CASES, "final": FINAL_CASES}


def candidate_facts():
    """Use one question-independent pool for both suites, including both quantity operations."""
    fixtures = Path(__file__).with_name("tests")
    cards = [json.loads(line) for line in (fixtures / "a4_pilot.jsonl").read_text(encoding="utf-8").splitlines()]
    export = json.loads((fixtures / "a4_export_only.jsonl").read_text(encoding="utf-8"))
    facts = answer_question("Compară prețul pe top.", cards, intent="compare").facts
    facts += answer_question("Valoarea totală.", [export]).facts
    difference = answer_question("Cu câte topuri diferă cantitățile?", cards, intent="quantity_difference")
    return facts + difference.highlights


def evaluate(model: str, cases: tuple[Case, ...], *, port: int, cpu_only: bool) -> dict:
    facts = candidate_facts()
    valid_ids = {fact.id for fact in facts}
    if len(valid_ids) != len(facts) or any(c.expected not in valid_ids for c in cases):
        raise ValueError("Lista de fapte conține duplicate sau lipsește o țintă de evaluare.")
    select = OllamaFactSelector(model=model, port=port, timeout=60, cpu_only=cpu_only)

    details = []
    for index, case in enumerate(cases):
        offset = (index * 5) % len(facts)
        start = perf_counter()
        selected, error = [], None
        try:
            selected = list(select(case.question, facts[offset:] + facts[:offset]))
            if not 1 <= len(selected) <= 3 or len(set(selected)) != len(selected) or not valid_ids.issuperset(selected):
                raise ValueError("ID-uri de fapte duplicate, absente sau necunoscute.")
        except (RuntimeError, ValueError) as failure:
            error = str(failure)
        elapsed = perf_counter() - start
        details.append({
            "question": case.question, "expected": case.expected,
            "selected": selected, "seconds": round(elapsed, 3), "error": error,
        })
        print(f"  {case.expected}: {error or ', '.join(selected)} ({elapsed:.2f} s)", flush=True)
        if error and index == 0:
            # Missing/unsupported model: let the other candidates run.
            break

    timed = [detail["seconds"] for detail in details if detail["error"] is None]
    top1 = sum(bool(detail["selected"]) and detail["selected"][0] == detail["expected"]
               for detail in details if detail["error"] is None)
    top3 = sum(detail["expected"] in detail["selected"]
               for detail in details if detail["error"] is None)
    result = {
        "candidate_count": len(facts), "model": model, "total": len(cases), "attempted": len(details), "valid": len(timed),
        "top1": top1, "top3": top3, "median_seconds": round(median(timed), 3) if timed else None,
        "p95_seconds": round(quantiles(timed, n=20, method="inclusive")[-1], 3) if len(timed) > 1 else None,
        "cases": details,
    }
    timing = f", mediană {result['median_seconds']:.2f} s" if timed else ""
    print(f"  top 1 {top1}/{len(cases)}, top 3 {top3}/{len(cases)}, "
          f"selecții valide {len(timed)}/{len(cases)}{timing}", flush=True)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("models", nargs="+")
    parser.add_argument("--suite", choices=SUITES, default="screening")
    parser.add_argument("--output", type=Path, help="Salvează rezultatele detaliate în JSON.")
    parser.add_argument("--ollama-port", type=int, default=11434)
    parser.add_argument("--ollama-cpu", action="store_true", help="Rulează modelul local pe CPU.")
    args = parser.parse_args()
    results = []
    for model in args.models:
        print(model, flush=True)
        results.append(evaluate(model, SUITES[args.suite], port=args.ollama_port, cpu_only=args.ollama_cpu))
        if args.output:
            args.output.write_text(json.dumps({
                "suite": args.suite, "cpu_only": args.ollama_cpu, "results": results,
            }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
