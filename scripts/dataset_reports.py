"""Render aggregate reports from measured counts, without reading any individual records."""

from __future__ import annotations

from datetime import date
from pathlib import Path


def number(value: int) -> str:
    return f"{value:,}".replace(",", ".")


def write_report(dataset: Path, name: str, text: str) -> None:
    # A trial must never replace a tracked full-collection report.
    directory = dataset / "reports"
    directory.mkdir(exist_ok=True)
    (directory / name).write_text(text.rstrip() + "\n", encoding="utf-8")


def coverage(report: dict) -> str:
    inputs = report["resources"]
    count = len(inputs)
    total = report["manifest_resources"]
    rows = report["tables"]["procurement_records"]
    if (
        not 0 < count <= total
        or count != report["tables"]["source_resources"]
        or len({r["resource_id"] for r in inputs}) != count
        or sum(r["input_rows"] for r in inputs) != rows
    ):
        raise ValueError("Inconsistent report coverage")
    years = sorted({int(item["year"]) for item in inputs})
    if len(years) == 1:
        period = str(years[0])
    elif len(years) == years[-1] - years[0] + 1:
        period = f"{years[0]}–{years[-1]}"
    else:
        period = ", ".join(map(str, years))
    scope = "Toate resursele din manifest" if count == total else "Selecție parțială"
    return (
        f"**{scope}** · Resurse {number(count)}/{number(total)} · {period} · "
        f"Rânduri importate **{number(rows)}**"
    )


def dataset_status(report: dict, bnr: dict, integrity: dict) -> str:
    t = report["tables"]
    q = report["quality"]
    cutoff = date.fromisoformat(report["as_of"])
    if (
        bnr["as_of"] != report["as_of"]
        or not integrity["checks"]
        or not all(integrity["checks"].values())
    ):
        raise ValueError("Inconsistent build cutoff or failed integrity check")
    eligible = t["procurement_records_clean"]
    if (
        eligible != q["usable_for_value_analysis"]
        or sum(item["usable_rows"] for item in report["per_year"]) != eligible
        or sum(item["rows"] for item in report["per_year"]) != t["procurement_records"]
    ):
        raise ValueError("Yearly counts disagree with the build")
    labels = {
        "missing_authority": "Autoritate absentă",
        "invalid_or_missing_amount": "Valoare absentă sau neinterpretabilă",
        "nonpositive_amount": "Valoare zero sau negativă",
        "missing_transaction_date": "Dată de tranzacție absentă",
        "date_out_of_supported_range": "Dată în afara intervalului acceptat",
        "exact_duplicate": "Repetare exactă a unui rând",
        "missing_or_invalid_cpv": "Cod CPV absent sau cu format nevalid",
    }
    kinds = {
        "direct_purchase": "Achiziții directe",
        "published_contract": "Contracte publicate",
        "subsequent_contract": "Contracte subsecvente",
    }
    if bnr["rate_policy"] == "dataset-v1-replay":
        policy = (
            "Am reprodus conversia în două etape din versiunea privată `dataset-v1`. "
            "Prima etapă a folosit arhivele până în 2025 inclusiv. Odată cu arhiva din 2026 "
            "am completat doar conversiile lipsă. Numărul conversiilor care păstrează o cotație "
            f"anterioară celei disponibile în arhiva completă este **{number(bnr['retained_earlier_quotes'])}**."
        )
    elif bnr["rate_policy"] == "latest-eligible" and bnr["retained_earlier_quotes"] == 0:
        policy = (
            "Am recalculat conversiile cu toate arhivele disponibile. Pentru fiecare monedă "
            "folosim cursul din ziua tranzacției sau ultima cotație anterioară eligibilă."
        )
    else:
        raise ValueError("Unrecognized BNR policy or inconsistent retained quotes")
    n = number
    lines = [
        "# Achiziții publice SEAP · De la exporturi la valorile analizabile",
        "",
        coverage(report),
        "",
        (
            "Un contract poate apărea în mai multe publicări. Numărul de rânduri nu măsoară "
            "numărul de achiziții unice sau de plăți efectuate."
        ),
        "",
        "| Selecție | Rânduri |",
        "| --- | ---: |",
        f"| Eligibile pentru analiza valorilor | **{n(eligible)}** |",
        f"| Excluse din analiză | {n(t['procurement_records'] - eligible)} |",
        (f"| Eligibile, cu un cod CPV în format valid | {n(t['procurement_records_ml'])} |"),
        "",
        "## Cum selectăm înregistrările",
        "",
        (
            f"Păstrăm pentru analiză rândurile cu autoritate, valoare pozitivă și dată de tranzacție "
            f"între 01.07.2005 și {cutoff:%d.%m.%Y}, inclusiv. Dintre rândurile cu aceeași amprentă "
            "a tuturor câmpurilor originale păstrăm în analiză un singur reprezentant. "
            "Baza locală păstrează și rândurile excluse pentru verificare."
        ),
        "",
        "| Semnal de calitate | Rânduri |",
        "| --- | ---: |",
    ]
    lines.extend(f"| {label} | {n(q[key])} |" for key, label in labels.items())
    lines.extend(
        [
            "",
            (
                "Semnalele se pot suprapune, deci nu se adună. Un cod CPV lipsă nu exclude automat "
                "valoarea. Verificarea formatului precedă căutarea în nomenclatorul CPV."
            ),
            "",
            "## Conversia istorică în euro",
            "",
            (
                f"Arhive anuale BNR **{n(bnr['archives'])}** · Cotații incluse **{n(bnr['official_quotes'])}** · "
                f"Ultima cotație **{date.fromisoformat(bnr['last_quote_date']):%d.%m.%Y}**"
            ),
            "",
            (
                f"Acceptăm doar cotații din ziua tranzacției sau cu cel mult {bnr['maximum_carry_forward_days']} "
                "zile înainte. "
                "Aplicăm multiplicatorul fiecărei cotații și rotunjim rezultatul la șase zecimale."
            ),
            "",
            policy,
            "",
            "| Rezultat | Rânduri |",
            "| --- | ---: |",
            f"| Valori convertite în EUR | {n(bnr['converted_rows'])} |",
            f"| Valori deja în EUR | {n(bnr['currency_already_eur'])} |",
            f"| Curs EUR indisponibil | {n(bnr['candidates_without_target_rate'])} |",
            f"| Curs al monedei de origine indisponibil | {n(bnr['candidates_without_base_rate'])} |",
            f"| Conversii în afara preciziei acceptate | {n(bnr['invalid_conversion_arithmetic'])} |",
            "",
            "## Limite și trasabilitate",
            "",
            (
                "Valoarea publicată descrie întreaga înregistrare. Pentru a calcula un preț unitar "
                "trebuie verificată separat cantitatea cumpărată și unitatea de măsură."
            ),
            "",
            (
                f"Numărul titlurilor cu un posibil e-mail este {n(integrity['title_rows_with_email_pattern'])}. "
                "Datele individuale rămân private. "
                "Identificatorul resursei, foaia și poziția în import permit verificarea locală."
            ),
            "",
            "## Acoperire pe an și categorie",
            "",
            "| Anul exportului | Categorie | Rânduri importate | Eligibile |",
            "| --- | --- | ---: | ---: |",
        ]
    )
    for item in report["per_year"]:
        lines.append(
            f"| {int(item['source_year'])} | {kinds[item['record_type']]} | "
            f"{n(item['rows'])} | {n(item['usable_rows'])} |"
        )
    return "\n".join(lines)
