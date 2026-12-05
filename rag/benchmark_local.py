"""Measure local fact selection independently of deterministic answer ordering."""

import argparse
import json
from pathlib import Path
from statistics import median
from time import perf_counter

from .answer import answer_question
from .ollama_selector import OllamaFactSelector


CASES = (
    ("Care achiziție are prețul de vânzare pe top mai mic?", "comparison.unit_price"),
    ("Ce diferență de cantitate explică diferența dintre cele două totaluri?", "comparison.quantity"),
    ("Ce preț de catalog apare la DA40892403?", "DA40892403.catalog_unit_price"),
    ("Care este valoarea totală din DA40953191?", "DA40953191.amount_total"),
    ("Câte topuri s-au cumpărat în DA40892403?", "DA40892403.quantity"),
    ("Cât a costat un top în DA40953191?", "DA40953191.sale_unit_price"),
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("models", nargs="+")
    parser.add_argument("--ollama-port", type=int, default=11434)
    parser.add_argument("--ollama-cpu", action="store_true", help="Rulează modelul local pe CPU.")
    args = parser.parse_args()
    fixture = Path(__file__).with_name("tests") / "a4_pilot.jsonl"
    cards = [json.loads(line) for line in fixture.read_text(encoding="utf-8").splitlines()]
    facts = answer_question(CASES[0][0], cards, intent="compare").facts
    valid_ids = {fact.id for fact in facts}

    for model in args.models:
        select = OllamaFactSelector(model=model, port=args.ollama_port, timeout=60, cpu_only=args.ollama_cpu)
        first_hits = included_hits = valid = 0
        times = []
        print(model, flush=True)
        for question, expected in CASES:
            start = perf_counter()
            try:
                selection = select(question, facts)
                if len(set(selection)) != len(selection) or not valid_ids.issuperset(selection):
                    raise ValueError("ID-uri de fapte duplicate sau necunoscute.")
            except (RuntimeError, ValueError) as error:
                print(f"  {expected}: {error}", flush=True)
                continue
            elapsed = perf_counter() - start
            times.append(elapsed)
            first_hits += selection[0] == expected
            included_hits += expected in selection
            valid += 1
            print(f"  {expected}: {', '.join(selection)} ({elapsed:.2f} s)", flush=True)
        timing = f", mediană {median(times):.2f} s" if times else ""
        print(f"  top 1 {first_hits}/{len(CASES)}, top 3 {included_hits}/{len(CASES)}, "
              f"selecții valide {valid}/{len(CASES)}{timing}", flush=True)


if __name__ == "__main__":
    main()
