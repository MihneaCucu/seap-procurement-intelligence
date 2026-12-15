"""Streamlit screen for the A4 assistant: question, status, comparison table and sources.

Run from the repository root:  streamlit run rag/app.py
"""

from dataclasses import asdict
from decimal import Decimal
import json
import os
from pathlib import Path
import sys

import streamlit as st

# `streamlit run` puts rag/ on the path, not the repository root that holds the package.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from rag.answer import Answer, Evidence, Fact, PriceRow  # noqa: E402
from rag.generation import OllamaGenerator  # noqa: E402
from rag.ollama_selector import DEFAULT_MODEL, OllamaFactSelector  # noqa: E402
from rag.pipeline import Result, ask  # noqa: E402
from rag.retrieve import load_cards  # noqa: E402


STATUS = {
    "ok": ("success", "Răspuns verificat"),
    "no_match": ("info", "Fără rezultate"),
    "insufficient_evidence": ("warning", "Dovezi insuficiente"),
    "needs_clarification": ("info", "Este nevoie de o precizare"),
    "model_unavailable": ("warning", "Modelul nu a răspuns · se afișează rezultatele verificate local"),
}
EXAMPLES = {
    "Comparație": "Care a avut prețul mai mic pe top între DA40892403 și DA40953191?",
    "Informație lipsă": "Cât a costat DA40737840 pe top?",
    "Fără rezultate": "Cât au costat tonerele la Brașov?",
}
FIELD_LABELS = {
    "amount_total": "valoare totală",
    "currency": "monedă",
    "quantity": "cantitate",
    "unit": "unitate",
    "sale_unit_price": "preț de vânzare",
    "catalog_unit_price": "preț de catalog",
    "paper_size": "format",
    "grammage_gsm": "gramaj",
    "sheets_per_ream": "coli/top",
}
SOURCE_KINDS = {"seap_export": "Export SEAP (data.gov.ro)", "sicap_page": "Fișa SICAP (e-licitatie.ro)"}
MISSING = "lipsă"


def number(value: Decimal | None) -> str:
    """Romanian grouping: 23.900 and 11,95. Missing values are shown, never guessed."""
    if value is None:
        return MISSING
    return format(value, ",f").translate(str.maketrans(",.", ".,"))


def table(rows: tuple[PriceRow, ...]) -> list[dict]:
    return [{
        "Referință DA": row.procurement_reference,
        "Valoare totală": number(row.amount_total),
        "Monedă": row.currency or MISSING,
        "Cantitate": number(row.quantity),
        "Unitate": row.unit or MISSING,
        "Preț de vânzare / unitate": number(row.sale_unit_price),
        "Preț de catalog / unitate": number(row.catalog_unit_price),
    } for row in rows]


def cited(fact: Fact) -> str:
    return f"{fact.text} " + " ".join(f"`{source}`" for source in fact.evidence_ids)


def show_source(evidence: Evidence) -> None:
    with st.container(border=True):
        kind = SOURCE_KINDS.get(evidence.kind, evidence.kind or "Sursă")
        st.markdown(f"**`{evidence.id}`** · {kind} · [deschide sursa]({evidence.url})")
        if evidence.source_row_number is not None:
            st.caption(f"Foaia {evidence.source_sheet or '?'}, rândul {evidence.source_row_number}")
        if evidence.excerpt:
            st.markdown(f"> {evidence.excerpt}")
        fields = ", ".join(FIELD_LABELS.get(field, field) for field in sorted(evidence.fields))
        st.caption(f"Susține: {fields}")


def to_json(value: object) -> str | list[str]:
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, frozenset):
        return sorted(value)
    raise TypeError(type(value).__name__)


def show_answer(result: Result) -> None:
    answer: Answer = result.answer
    kind, label = STATUS.get(answer.status, ("error", answer.status))
    getattr(st, kind)(f"**{label}** · {answer.explanation}")

    highlights = answer.highlights
    generation = result.generation
    if generation and generation.status == "generated":
        st.subheader("Răspuns generat local")
        st.markdown(generation.text)
        st.caption("Surse pentru răspuns · " + " · ".join(generation.evidence_ids))
        if generation.explanation:
            highlights = tuple(fact for fact in highlights if fact.id != "comparison.quantity")
            st.markdown(generation.explanation)
            st.caption("Surse pentru explicație · " + " · ".join(generation.explanation_sources))
        elif generation.explanation_expected:
            st.caption("Pentru diferența dintre totaluri se afișează calculele verificate în Python.")
        # Keep the original fact visible when it also gives a requested conversion to bani.
        highlights = tuple(fact for fact in highlights
                           if fact.id != generation.fact_id or "ban" in fact.text)
    elif generation:
        reason = {
            "skipped": "Întrebarea nu are un răspuns complet verificat. Modelul nu a fost apelat.",
            "unsupported": "Pentru acest tip de întrebare se folosește direct calculul local.",
            "rejected": "Textul modelului nu a trecut verificarea. Se afișează răspunsul calculat local.",
            "unavailable": "Modelul nu a răspuns. Se afișează răspunsul calculat local.",
        }
        st.caption(reason[generation.status])

    if highlights:
        st.subheader("Calcule și detalii" if generation and generation.text else "Pe scurt")
        st.markdown("\n".join(f"- {cited(fact)}" for fact in highlights))

    if answer.rows:
        st.subheader("Tabel de comparație")
        st.dataframe(table(answer.rows), hide_index=True, width="stretch")
        if any(MISSING in row.values() for row in table(answer.rows)):
            st.caption("„lipsă” înseamnă că sursele nu documentează valoarea. Asistentul nu o estimează.")

    if answer.facts:
        with st.expander(f"Toate faptele verificate ({len(answer.facts)})"):
            st.markdown("\n".join(f"- {cited(fact)}" for fact in answer.facts))

    if answer.evidence:
        st.subheader(f"Surse ({len(answer.evidence)})")
        for evidence in answer.evidence:
            show_source(evidence)

    with st.expander("Cum au fost găsite fișele"):
        filters = dict(result.retrieval.filters)
        st.markdown("**Filtre aplicate:** " + (", ".join(f"{FIELD_LABELS.get(k, k)} = {v}" for k, v in filters.items())
                                                 or "niciunul"))
        hits = [{"Referință DA": hit.id, "Scor": hit.score} for hit in result.retrieval.hits]
        if hits:
            st.dataframe(hits, hide_index=True)
        else:
            st.markdown("Nicio fișă găsită.")

    with st.expander("Răspunsul complet (JSON)"):
        payload = asdict(answer)
        if generation:
            payload["generation"] = asdict(generation)
        st.code(json.dumps(payload, default=to_json, ensure_ascii=False, indent=2), language="json")


@st.cache_data
def cards() -> list[dict]:
    return load_cards()


def use_example(question: str) -> None:
    st.session_state.question = question


def ollama_port() -> int:
    try:
        port = int(os.getenv("SEAP_OLLAMA_PORT", "11434"))
    except ValueError:
        port = 0
    if 1024 <= port <= 65535:
        return port
    st.warning("Port Ollama invalid. Se folosește portul implicit 11434.")
    return 11434


def main() -> None:
    st.set_page_config(page_title="SEAP · Asistent A4", page_icon="📄", layout="wide")
    records = cards()

    with st.sidebar:
        st.header("Setări")
        use_model = st.toggle("Folosește modelul local (Ollama)", value=os.getenv("SEAP_GENERATE") == "1",
                              help="Dezactivează pentru a folosi numai răspunsul calculat în Python.")
        selector = generator = None
        if use_model:
            mode = st.radio("Rolul modelului", ["Generare RAG", "Ordonarea faptelor"])
            model = st.text_input("Model", value=os.getenv("SEAP_OLLAMA_MODEL", DEFAULT_MODEL))
            port = st.number_input("Port Ollama", min_value=1024, max_value=65535,
                                   value=ollama_port())
            if mode == "Generare RAG":
                generator = OllamaGenerator(model=model, port=int(port))
                st.caption("Modelul formulează răspunsul din datele găsite. Python verifică cifrele și sursele.")
            else:
                selector = OllamaFactSelector(model=model, port=int(port))
        st.divider()
        st.subheader(f"Fișe disponibile ({len(records)})")
        for record in records:
            st.caption(f"**{record['procurement_reference']}** · {record.get('authority_name') or '—'}")
        st.caption("Extras de test din pilotul A4. Nu este dataset-ul complet.")

    st.title("Asistent pentru achiziții de hârtie A4")
    st.caption("Caută și compară achiziții SEAP de hârtie A4. Fiecare cifră are o sursă verificabilă.")

    columns = st.columns(len(EXAMPLES))
    for column, (name, question) in zip(columns, EXAMPLES.items()):
        column.button(name, on_click=use_example, args=(question,), width="stretch")

    with st.form("ask"):
        question = st.text_input("Întrebare", key="question",
                                 placeholder="Unde a fost mai ieftin pe top, la Târgoviște sau în Gorj?")
        submitted = st.form_submit_button("Întreabă", type="primary")

    if question.strip() or submitted:
        try:
            with st.spinner("Se verifică sursele și se pregătește răspunsul…"):
                result = ask(question, records=records, select_facts=selector, generate=generator)
        except ValueError as error:
            st.error(f"Întrebarea nu a putut fi procesată: {error}")
            return
        show_answer(result)


main()
