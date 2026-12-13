# app

A Streamlit screen for the A4 assistant. It shows the question, the answer status, the comparison table and every source, with a link and the sheet and row in the export. It runs on the test cards in `rag/tests/`. You do not need the private dataset, an API key or Ollama.

## Run

Use Python 3.13. From the repository root:

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
python -m pip install -r rag/requirements.txt
streamlit run rag/app.py
```

Open http://localhost:8501. The three buttons above the question reproduce the demo cases:

| Button | Question | Expected status |
| --- | --- | --- |
| Comparație | Care a avut prețul mai mic pe top între DA40892403 și DA40953191? | `ok`: 11,95 vs 12,20 RON/top, a difference of 0,25 RON/top, with four sources |
| Informație lipsă | Cât a costat DA40737840 pe top? | `insufficient_evidence`: the total of 800,50 RON is shown, and quantity and unit price are marked `lipsă` |
| Fără rezultate | Cât au costat tonerele la Brașov? | `no_match`: no cards are found |

## How it works

`rag/pipeline.py` has one function, `ask(question)`. It runs `retrieve` and then `answer_question` on the hits. The app and `rag/tests/test_pipeline.py` both call it, so the screen shows the same answer that the tests check.

The optional local model (sidebar toggle) only reorders facts that have already been verified. If Ollama is not running, or the model returns an unknown fact ID, the status becomes `model_unavailable`, and the table and sources stay the same as without the model.

## Test

```bash
python -m pytest rag/tests/test_pipeline.py
```

These tests cover the three cases above, a failing model and a model that cites an unknown source. They also start the app headless and check what it renders.

## Known problems found while building the screen

- "Cât a costat hârtia A4 la spitalul din Cluj?" returns three cards, none of them from Cluj. The words *hârtie* and *spital* match, and nothing checks the city. The answer then asks for clarification instead of reporting no results.
- "Care e prețul pe top la hârtia A4 de 90 g?" keeps DA40737840, whose grammage is undocumented, and asks for a DA reference. It does not say that no 90 g card exists.
- "Care a avut prețul mai mic pe top?" without DA references includes DA40737840 and returns `insufficient_evidence` (see `RETRIEVE.md`).
