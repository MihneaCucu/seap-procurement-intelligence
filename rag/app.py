"""Streamlit screen for the A4 assistant: question, status, comparison table and sources.

Run from the repository root:  streamlit run rag/app.py
"""

from dataclasses import asdict
from decimal import Decimal
import json
from pathlib import Path
import sys

import streamlit as st

# `streamlit run` puts rag/ on the path, not the repository root that holds the package.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from rag.answer import Answer, Evidence, Fact, PriceRow  # noqa: E402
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

    if answer.highlights:
        st.subheader("Pe scurt")
        st.markdown("\n".join(f"- {cited(fact)}" for fact in answer.highlights))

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
        st.code(json.dumps(asdict(answer), default=to_json, ensure_ascii=False, indent=2), language="json")


@st.cache_data
def cards() -> list[dict]:
    return load_cards()


def use_example(question: str) -> None:
    st.session_state.question = question


def main() -> None:
    st.set_page_config(page_title="SEAP · Asistent A4", page_icon="📄", layout="wide")
    records = cards()

    with st.sidebar:
        st.header("Setări")
        use_model = st.toggle("Folosește modelul local (Ollama)", value=False,
                              help="Modelul doar ordonează faptele deja verificate. Fără el, răspunsul e calculat local.")
        selector = None
        if use_model:
            model = st.text_input("Model", value=DEFAULT_MODEL)
            port = st.number_input("Port Ollama", min_value=1024, max_value=65535, value=11434)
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
                                 placeholder="De exemplu: Care a avut prețul mai mic pe top?")
        submitted = st.form_submit_button("Întreabă", type="primary")

    if question.strip() or submitted:
        try:
            result = ask(question, records=records, select_facts=selector)
        except ValueError as error:
            st.error(f"Întrebarea nu a putut fi procesată: {error}")
            return
        show_answer(result)


main()
