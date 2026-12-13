# evaluation

`python -m rag.evaluate` runs a fixed set of questions through `rag.pipeline.ask`, the same call the Streamlit screen makes, so it measures search and answer together. For each question it writes the expected result, the result received and the reason it was accepted or rejected to `rag/eval/results-test.md` and `.json`.

```bash
python -m rag.evaluate              # fixed test set
python -m rag.evaluate --set dev    # development questions
python -m rag.evaluate --ollama     # also rank facts with the local model (needs Ollama)
```

## Sets

- `rag/eval/test.jsonl` contains 15 questions, fixed before the first run and not changed after seeing the results. It has 6 searches, 3 numeric questions, 3 questions with insufficient or mismatched evidence, and 3 integration errors. The wording does not reuse the development questions or the benchmark questions in `benchmark_local.py`.
- `rag/eval/dev.jsonl` contains the questions used while building the screen, including the known failures. Use this set to try changes. Do not tune on `test.jsonl`.

| Kind | What passes |
| --- | --- |
| Search | A relevant card is in the top 3. For comparisons (`need_all`), both cards must be there. The report also counts how often a relevant card is ranked first. |
| Numeric | The status is `ok`. The value in the table, the currency and the unit are exact (`Decimal`). The expected source is among the answer's sources and is cited by the highlighted fact. |
| Insufficient evidence | The status is one of the accepted statuses, and the explanation names what is missing or mismatched. |
| Integration | A simulated model that is down, cites an unknown source or returns a number instead of a fact ID gives `model_unavailable`. The table and sources stay identical to the local answer. |

## Results · 13.12.2026, commit d0f6ad3, 3 test cards, lexical search, no model

| Kind | Result | Target |
| --- | ---: | --- |
| Search | 6/6, all ranked first | ≥ 5/6 · met |
| Numeric | 3/3 | 3/3 · met |
| Insufficient evidence | 1/3 | 3/3 · **not met** |
| Integration errors | 3/3 | 3/3 · met |

Failures in the test set:

- **R3**, "Câte topuri de hârtie A3 a cumpărat spitalul din Târgoviște?", answers `no_match` with "Nu am găsit instituția cerută". The hospital is in the cards. The real reason is that it bought A4: retrieval drops the card for its documented format, and the answer then blames the institution. **Real error**: the reason given to the user is wrong.
- **R2**, "Care este prețul pe top la DA40892403 în euro?", answers `needs_clarification` with "Pilotul compară valori în RON. Dorești sumele publicate în lei?". The criterion fixed in advance required the explanation to name EUR or the currency, and it names only RON and lei. On manual review the answer is acceptable. It stays counted as a failure because the criterion was fixed before the run.

Failures in the dev set: D4, the Cluj question, returns three unrelated cards. D5, the 90 g question, asks for a DA reference instead of reporting that no 90 g card exists. Both are described in `APP.md`.

## Limits

- The corpus has 3 cards, so "in the top 3" is almost always true. Ranking first is the more informative number, and the cards each search returns are listed in the report.
- 15 questions measure the demo cases. They do not estimate accuracy on the 20–30 card corpus. Rerun the same set when that corpus arrives.
- Comparing lexical search with embeddings is not done yet. It needs the semantic variant of `retrieve`.
