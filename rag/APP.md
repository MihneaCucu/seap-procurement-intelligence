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
2. For a supported question, the local model receives structured data derived from cited facts. It writes the lead sentence in Romanian. In a two-card comparison it can also explain why the cheaper purchase per ream has a higher total. The prompt keeps price and volume comparisons separate, since the subjects can differ.
3. Python validates the complete sentence against a narrow Romanian grammar for the fact. It checks the ID, both references for comparisons, direction, value, units and price type. The second sentence requires two reconciled totals, a lower unit price for the larger order, and a whole-number quantity ratio. Python checks the references, the ordering of totals and the ratio. If only that sentence fails, the valid price sentence stays visible with the original calculations. Each sentence has its own citations.
4. **Răspuns generat local** marks accepted text. If generation times out, is unavailable or fails validation, the app displays the original verified response with an explanation. Turn off the toggle at any point to use the default path. **Ordonarea faptelor** preserves the older, selection-only mode.

Generation covers two unequal sale prices per ream and single-record total, sale price, catalogue price and whole-ream quantity questions. Ties, aggregates and other formats keep the deterministic response. Missing evidence, empty retrieval and ambiguous requests bypass the model. The grammar can reject valid paraphrases. This pilot uses three cards, and its checks cannot establish whether the published data or the retrieval decision is correct.

The JSON view keeps the original answer fields. When generation is enabled, `generation.status` records `generated`, `rejected`, `unavailable`, `unsupported` or `skipped`. Only accepted sentences carry text and citations. The Python API is `ask(question, generate=OllamaGenerator(...))` from `rag.pipeline` and `rag.generation`.

## Questions to try

- “De ce este totalul din Târgoviște mai mare decât în Gorj?” compares two sales and checks both quantity × unit price calculations. The price claim cites both SICAP cards. The explanation also cites both export rows.
- “Cât au costat împreună DA40892403 și DA40953191?” returns the sum of the two published totals in Python.
- “Care este prețul mediu ponderat pe top pentru DA40892403 și DA40953191?” divides the sum of reconciled totals by the sum of quantities and rounds once to the nearest ban, half up. Missing quantities, incompatible specifications or inconsistent totals block the calculation. An unspecified mean prompts for clarification.

The generic comparison still includes the third card with an undocumented unit price. Specify the two buyers or their references to compare them.

## Test

```bash
python -m unittest discover -s rag/tests
# Optional, with the local Ollama server and environment variables above
SEAP_TEST_OLLAMA=1 python -m unittest rag.tests.test_generation.LiveGenerationTest
```

The offline tests cover the existing pipeline, invalid model responses, source mapping, fallback and switching modes in Streamlit. The opt-in test requires a generated and validated answer to the comparison. A fallback fails that test. The benchmark in [EVALUATION.md](EVALUATION.md) measures the original pipeline separately.

## Paired generation check

With the same Ollama settings, run `python -m rag.evaluate_generation`. It prints JSON to standard output. The 14 development cases use the same three public cards. The script runs each case first without a model and then with generation enabled. It checks the expected status, key figures or refusal reason, fact IDs, cited sources and equality of the underlying results. It records the first request separately from the median of later eligible requests.

Read the status counts alongside the explanation count. A fallback can preserve all the correct figures without producing any prose. Eight cases request generation, including four comparisons. Two arithmetic cases use Python directly and four cases have no supported answer. The command exits with an error on a failed check, an unavailable provider or a missing explanation for the demo comparison. These cases measure regression on known examples. They cannot establish accuracy on unseen acquisitions or a gain from using an LLM.

## Known problems found while building the screen

- "Cât a costat hârtia A4 la spitalul din Cluj?" returns three cards, none of them from Cluj. The words *hârtie* and *spital* match, and nothing checks the city. The answer then asks for clarification instead of reporting no results.
- A grammage filter can retain a card whose grammage is undocumented. The answer reports insufficient evidence and names the requested specification.
- "Care a avut prețul mai mic pe top?" without DA references includes DA40737840 and returns `insufficient_evidence` (see `RETRIEVE.md`).
