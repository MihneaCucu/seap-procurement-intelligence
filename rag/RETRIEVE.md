# retrieve

```python
from rag.answer import answer_question
from rag.retrieve import retrieve

result = retrieve(question)                      # or retrieve(question, {"grammage_gsm": 80}, records=cards, limit=5)
answer = answer_question(question, [hit.record for hit in result.hits])
```

```bash
python -m rag.retrieve "Care e prețul pe top la spitalul din Târgoviște?"
```

- A DA reference in the question is an exact lookup. Otherwise cards are ranked by the words shared with title and buyer name, with or without diacritics. A question made only of generic words ("Care e mai ieftin pe top?") keeps every card.
- Filters (`paper_size`, `grammage_gsm`, `sheets_per_ream`, `currency`, `unit`) come from the question; explicit ones override. A card is dropped only for a different value backed by evidence. Missing values are kept, so the answer layer can report them.
- `score` is 1.0 for a DA match, 0–1 for word matches, 0 when nothing narrowed the search. An empty result is valid.

## Known limits

- Retrieval does not know which cards a generic comparison means. On the three test cards, "Care a avut prețul mai mic pe top?" keeps DA40737840, which has no unit price, so `answer_question` returns `insufficient_evidence`. Naming the two DA references gives the comparison.
- Stemming and the stopword list are hand-written. An unlisted question word can empty the result.
- Tested on the three A4 pilot cards and one synthetic 90 g card. Recall on a larger corpus is not measured, and there is no embedding comparison yet.
