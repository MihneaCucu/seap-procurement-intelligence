"""Write aggregate screening and validation results inside the current build."""

from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path

from dataset_reports import coverage, number, write_report

ROOT = Path(__file__).resolve().parents[1]
SIGNALS = {
    "email_pattern": "Adresă de e-mail",
    "phone_pattern": "Număr cu format de telefon românesc",
    "possible_person_identifier": "Posibil identificator personal de 13 cifre",
    "possible_bank_account": "Posibil IBAN românesc",
    "person_context": "Indiciu de adresă sau contact personal",
    "records_with_any_signal": "Cel puțin un semnal",
}
ORGANIZATIONS = {
    "supported_legal_entity": "Potrivire susținută cu o persoană juridică",
    "supported_person_form": "Potrivire cu o formă PFA, II, IF, PF sau AF",
    "identifier_found_name_review": "Identificator găsit, denumire de verificat",
    "ambiguous_registry_identifier": "Mai multe înregistrări ONRC pentru identificator",
    "not_found_in_snapshot": "Identificator absent din registrul consultat",
    "missing_identifier": "Identificator lipsă",
    "foreign_not_checked": "Entitate străină în afara verificării",
    "identifier_found_form_review": "Identificator găsit, formă juridică de verificat",
}
CPV = {
    "known_cpv2008": "Cod prezent în versiunea 2008",
    "known_in_both_versions": "Cod prezent în ambele versiuni",
    "known_legacy2003": "Cod din versiunea 2003",
    "legacy_code_after_2008_review": "Cod vechi folosit după schimbarea versiunii",
    "cpv2008_before_effective_date_review": "Cod din 2008 folosit înainte de intrarea în vigoare",
    "recovered_unique_rev2_label": "Cod derivat dintr-o denumire unică Rev.2",
    "missing_code_unresolved": "Cod lipsă, nerecuperat",
    "not_in_reference_catalogs": "Cod absent din nomenclatoare",
    "check_digit_or_version_review": "Cifră de control sau versiune de verificat",
}
PRIORITIES = {
    "high_priority_review": "Prioritate ridicată",
    "reference_match_review": "Aceeași referință și același câmp de anunț",
    "similar_purchase_review": "Descrieri similare",
}


def table(counts: dict, labels: dict, unit: str) -> list[str]:
    # Only emit known labels and integer counts. Never copy free text from the local metadata.
    if counts.keys() - labels.keys():
        raise ValueError(f"Unknown category in {unit}")
    lines = [f"| Rezultat | {unit} |", "| --- | ---: |"]
    for key, label in labels.items():
        lines.append(f"| {label} | {number(counts.get(key, 0))} |")
    return lines


def refinement_report(build: dict, audit: dict) -> str:
    n = number
    totals = audit["tables"]
    rows = build["tables"]["procurement_records"]
    organizations = totals["organization_registry_checks"]
    pairs = totals["approximate_duplicate_candidates"]
    if not audit["checks"] or not all(audit["checks"].values()):
        raise ValueError("Incomplete refinement audit")
    if (
        totals["privacy_record_checks"] != rows
        or totals["cpv_validation"] != rows
        or sum(audit["cpv_status"].values()) != rows
        or sum(audit["organization_status"].values()) != organizations
        or organizations != build["tables"]["organizations"]
        or sum(audit["duplicate_candidate_priorities"].values()) != pairs
    ):
        raise ValueError("Refinement counts disagree with the build")
    snapshot = date.fromisoformat(audit["onrc_snapshot_date"])
    lines = [
        "# Achiziții publice SEAP · Verificarea și filtrarea datelor",
        "",
        coverage(build),
        "",
        (
            f"Verificările de text și CPV se aplică tuturor rândurilor importate. "
            f"Filtrarea pentru analiza valorilor păstrează **{n(build['tables']['procurement_records_clean'])}** "
            "dintre acestea. Rapoartele includ doar totaluri. Tabelele de lucru rămân private."
        ),
        "",
        "## Date personale",
        "",
        (
            "Verificăm titlurile, referințele achizițiilor și ale anunțurilor, etichetele CPV originale, "
            "denumirile autorităților, loturile și tipurile de contracte și proceduri."
        ),
        "",
        *table(audit["privacy_signals"], SIGNALS, "Rânduri semnalate"),
        "",
        (
            "Categoriile se pot suprapune. Un semnal poate fi un cod de produs sau un contact instituțional. "
            "Regulile pot omite nume de persoane și nu garantează anonimizarea."
        ),
        "",
        "| Câmpuri ascunse | Rânduri |",
        "| --- | ---: |",
        f"| Textul achiziției în `procurement_analysis_refined` | {n(audit['screened_analytical_rows_withheld'])} |",
        f"| Identitatea furnizorului în `supplier_analysis_screened` | {n(audit['supplier_rows_withheld'])} |",
        "",
        (
            "Ascundem câmpurile text în rândurile eligibile marcate. Afișăm furnizorul doar "
            "dacă identificatorul și numele corespund unei persoane juridice și verificările "
            "suplimentare nu indică date de contact sau o formă de persoană fizică."
        ),
        "",
        "## Organizații și furnizori",
        "",
        (
            f"Am comparat identificatorii și denumirile normalizate cu [registrul ONRC din "
            f"{snapshot:%d.%m.%Y}](https://data.gov.ro/dataset/firme-{snapshot:%d-%m-%Y}). "
            "Pentru potrivirile acceptate cerem un identificator unic în registru și o similaritate "
            "Jaro–Winkler de cel puțin 0,90 pentru România sau 0,98 când țara lipsește."
        ),
        "",
        *table(audit["organization_status"], ORGANIZATIONS, "Organizații provizorii"),
        "",
        (
            f"Înainte de verificare, numărul identificatorilor provizorii este {n(organizations)}. "
            f"După gruparea potrivirilor susținute de registru, numărul identităților este "
            f"**{n(audit['canonical_organizations'])}**. "
            "Registrul consultat nu certifică forma juridică ori activitatea unei firme la data unui "
            "contract istoric. Absența unei instituții publice din registru poate fi firească."
        ),
        "",
        "## Coduri CPV",
        "",
        (
            "Folosim [nomenclatorul CPV 2008 și corespondența istorică TED](https://ted.europa.eu/ro/simap/cpv). "
            "Alegem versiunea după data publicării sau, în lipsa acesteia, după data tranzacției. "
            "Dacă versiunea rămâne incertă, nu atribuim automat o etichetă actuală."
        ),
        "",
        *table(audit["cpv_status"], CPV, "Rânduri"),
        "",
        (
            "Pentru a deriva un cod lipsă cerem o denumire normalizată cu o singură potrivire, "
            "marcajul Rev.2 și o dată compatibilă. Păstrăm codul original în baza locală și marcăm "
            "originea celui derivat în `cpv_code_origin`."
        ),
        "",
        (
            "Vederea `procurement_records_ml_v2` păstrează rânduri eligibile cu versiune CPV "
            f"identificată și fără semnale în câmpurile scanate. Numărul lor este **{n(audit['ml_v2_rows'])}**."
        ),
        "",
        "## Perechi candidate la verificarea duplicatelor",
        "",
        (
            f"Perechi candidate **{n(pairs)}** · Înregistrări distincte implicate "
            f"**{n(audit['records_in_approximate_candidate_pairs'])}**"
        ),
        "",
        (
            "O înregistrare poate apărea în mai multe perechi. Nu eliminăm automat perechile candidate."
        ),
        "",
        *table(audit["duplicate_candidate_priorities"], PRIORITIES, "Perechi candidate"),
        "",
        (
            "Grupăm după autoritate, furnizor, tip de înregistrare, zi, monedă, valoare rotunjită "
            "la două zecimale, CPV și lot. În fiecare grup comparăm referințele, anunțurile și "
            "descrierile. Pentru similaritatea descrierilor cerem minimum 12 caractere și comparăm "
            "cel mult primele 1.000, cu un prag de 0,98."
        ),
        "",
        (
            f"Grupuri cu peste 20 de rânduri excluse din comparațiile două câte două · **{n(audit['oversized_duplicate_blocks_not_paired'])}**. "
            "Metoda poate omite dubluri din grupuri diferite sau mari."
        ),
    ]
    sample = audit.get("duplicate_source_comparisons")
    if sample is not None:
        sizes = sample["sample_by_priority"]
        if sum(sizes.values()) != sample["pairs_compared"] or any(
            size > audit["duplicate_candidate_priorities"].get(key, 0)
            for key, size in sizes.items()
        ):
            raise ValueError("Inconsistent sample counts")
        lines.extend(
            [
                "",
                (
                    "Pentru verificarea manuală selectăm determinist cel mult zece perechi pe nivel. "
                    f"Numărul perechilor comparate automat în surse este **{n(sample['pairs_compared'])}**. "
                    "Eșantionul nu estimează frecvența duplicatelor reale."
                ),
                "",
                *table(sizes, PRIORITIES, "Perechi comparate"),
            ]
        )
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=ROOT / "data/processed/unified-v1")
    out = parser.parse_args().dataset
    build = json.loads((out / "dataset_report.json").read_text(encoding="utf-8"))
    audit = json.loads((out / "refinement_report.json").read_text(encoding="utf-8"))
    write_report(out, "refinement-report.md", refinement_report(build, audit))


if __name__ == "__main__":
    main()
