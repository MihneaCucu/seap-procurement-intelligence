# build_corpus

Builds `corpus.jsonl` (one card per DA) and `manifest.json` from the private extract
`seap-build-corpus-t3-2026-v2.zip` (release `dataset-2026-q1-q3-v1` in `seap-data`).

```bash
pip install -r dataset/requirements.txt          # duckdb, only needed to read the Parquet extract
python -m rag.corpus --data <unzipped v2 archive> --out <folder outside the repo>
```

With v2 the three demo cards (DA40892403, DA40953191, DA40737840) all come from the data, with `authority_id`, and equal the reviewed fixtures. The manifest reports 0 conflicts and one exact duplicate (Gorj).

- **Join.** The export row gives `amount_total`, `currency`, buyer (`authority_name`, `authority_id`), CPV, title and date. The SICAP page gives quantity, unit, unit prices and the paper spec. They are joined by the DA reference and, for the SICAP page, by `record_id` of the selected export row.
- **Evidence.** Each card has `DA….export` and, when a SICAP page exists, `DA….sicap`. Each evidence entry lists in `fields` the values it backs. Values without evidence stay `null`. Decimals are strings (`"12.20"`), never floats.
- **Excerpts.** For the three pilot DAs the reviewed wording in `pilot_sources.json` is kept verbatim (`provenance.py` checks it). Other DAs get an excerpt generated from the same template; a test checks that the template reproduces the reviewed wording.
- **Repetitions and conflicts.** All occurrences of a DA are listed in the manifest under `references`. An exact duplicate is a repetition and its total is counted once. A different total, quantity × price ≠ SICAP total, or SICAP total ≠ export total is a conflict: it is listed, not repaired, and the command exits with code 1. Two eligible rows without a SICAP link produce no card.
- **`--keep-cards`** (optional, not needed with v2). Copies reviewed cards whose DA is not in the extract. The manifest marks them `"origin": "copied"`. Data always wins over a kept copy.

## Manifest

`version` (release + corpus hash), `period`, `cards`, `cards_with_unit_price`, `cards_total_only`, `conflicts`, input files with SHA-256 and row counts, the export source with its SHA-256, and per-DA `references`.

The T3 2026 export was replaced on data.gov.ro. Row numbers in the evidence refer to the version named by `sha256_used`; the revised positions are in the extract's `manifest.json`. Match versions by DA and amount.

## Tests

```bash
python -m pytest -q rag/tests/test_corpus.py                                   # no private data needed
SEAP_CORPUS_DATA=<unzipped v2 archive> python -m pytest -q rag/tests/test_corpus.py  # also rebuilds from the extract
```

## Known limits

- The extract covers two SICAP pages and one export-only purchase. Extending to 20–30 cards needs more SICAP data.
- `parse_spec` reads format, grammage and sheets per ream with regular expressions tested on the pilot wording only.
- Conflicts are reported in the manifest, not on the card; `answer_question` does not see them.
- Keep the generated corpus in `seap-data`, not in this public repository.
