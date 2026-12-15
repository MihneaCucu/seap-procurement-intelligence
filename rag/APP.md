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

## Optional local generation

The default path runs entirely in Python. To try retrieval-augmented generation, start Ollama on the same computer with a locally installed Gemma model. Check the exact model name with `ollama list`. Turn on **Folosește modelul local (Ollama)** in the sidebar, select **Generare RAG**, set the model and port, then click **Comparație**. The app connects only to 127.0.0.1. Use a local model and keep Ollama cloud features disabled for an offline demo.

These optional environment variables set the startup defaults. The example assumes that the named model is already installed on port 11434.

```bash
export SEAP_OLLAMA_MODEL='gemma4:e4b-it-q4_K_M'
export SEAP_OLLAMA_PORT=11434
SEAP_GENERATE=1 python -m streamlit run rag/app.py --server.address=127.0.0.1
```

1. The existing search retrieves the cards. Python checks the evidence and computes the result with Decimal.
2. For a supported question, the local model receives the question and one structured, cited fact. It writes the lead sentence in Romanian. The prompt contains the values and relation without a prewritten answer.
3. Python validates the complete sentence against a narrow Romanian grammar for the fact. It checks the ID, both references for comparisons, direction, value, units and price type. Source links come from the verified fact. Supporting calculations and the table stay available.
4. **Răspuns generat local** marks accepted text. If generation times out, is unavailable or fails validation, the app displays the original verified response with an explanation. Turn off the toggle at any point to use the default path. **Ordonarea faptelor** preserves the older, selection-only mode.

Generation covers two unequal sale prices per ream and single-record total, sale price, catalogue price and whole-ream quantity questions. Ties, aggregates and other formats keep the deterministic response. Missing evidence, empty retrieval and ambiguous requests bypass the model. The grammar can reject valid paraphrases. This pilot uses three cards, and its checks cannot establish whether the published data or the retrieval decision is correct.

The JSON view keeps the original answer fields. When generation is enabled, `generation.status` records `generated`, `rejected`, `unavailable`, `unsupported` or `skipped`. Only accepted sentences carry text and citations. The Python API is `ask(question, generate=OllamaGenerator(...))` from `rag.pipeline` and `rag.generation`.

## Test

```bash
python -m unittest discover -s rag/tests
# Optional, with the local Ollama server and environment variables above
SEAP_TEST_OLLAMA=1 python -m unittest rag.tests.test_generation.LiveGenerationTest
```

The offline tests cover the existing pipeline, invalid model responses, source mapping, fallback and switching modes in Streamlit. The opt-in test requires a generated and validated answer to the comparison. A fallback fails that test. The benchmark in [EVALUATION.md](EVALUATION.md) measures the original pipeline separately.

## Known problems found while building the screen

- "Cât a costat hârtia A4 la spitalul din Cluj?" returns three cards, none of them from Cluj. The words *hârtie* and *spital* match, and nothing checks the city. The answer then asks for clarification instead of reporting no results.
- "Care e prețul pe top la hârtia A4 de 90 g?" keeps DA40737840, whose grammage is undocumented, and asks for a DA reference. It does not say that no 90 g card exists.
- "Care a avut prețul mai mic pe top?" without DA references includes DA40737840 and returns `insufficient_evidence` (see `RETRIEVE.md`).
