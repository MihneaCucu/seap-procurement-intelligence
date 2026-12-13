# Evaluare RAG · setul `dev`

- Data: 2026-12-13 · commit `d0f6ad3`
- Corpus: 3 fișe (a4_pilot.jsonl, a4_export_only.jsonl), sha256 2dfef402dbd5
- Căutare: lexicală (`rag/retrieve.py`), fără embeddings
- Model: fără model (răspuns calculat local)

| Tip | Rezultat | Țintă |
| --- | ---: | --- |
| Căutare | 0/1 (pe locul 1: 0/1) | — |
| Numerică | 1/1 | — |
| Dovezi insuficiente | 3/4 | — |

| ID | Întrebare | Așteptat | Primit | ✓ | Motiv |
| --- | --- | --- | --- | :---: | --- |
| D1 | Care a avut prețul mai mic pe top între DA40892403 și DA40953191? | DA40892403 sale_unit_price = 11.95 RON/top; DA40953191 sale_unit_price = 12.20 RON/top; diferență 0,25 · sursă DA40892403.sicap, DA40953191.sicap | [ok] DA40892403 are cel mai mic preț de vânzare afișat, cu 0,25 RON/top mai puțin decât DA40953191. | ✅ | valoare, unitate și sursă corecte |
| D2 | Cât a costat DA40737840 pe top? | insufficient_evidence, motiv despre preț de vânzare | [insufficient_evidence] Câmpul «preț de vânzare» nu este documentat pentru DA40737840. Lipsește și cantitatea cumpărată. Totalul singur nu indică prețul pe top. | ✅ | stare și motiv corecte |
| D3 | Cât au costat tonerele la Brașov? | no_match, motiv despre Nu am găsit | [no_match] Nu am găsit o fișă potrivită în extrasul A4 disponibil. | ✅ | stare și motiv corecte |
| D4 | Cât a costat hârtia A4 la spitalul din Cluj? | nicio fișă | 1. DA40737840, 2. DA40892403, 3. DA40953191 | ❌ | a returnat 3 fișe nepotrivite |
| D5 | Care e prețul pe top la hârtia A4 de 90 g? | no_match / insufficient_evidence, motiv despre 90 | [needs_clarification] Indică referința DA pentru instituția solicitată. | ❌ | stare needs_clarification; motivul nu numește informația cerută |
| D6 | Care a avut prețul mai mic pe top? | insufficient_evidence / needs_clarification, motiv despre DA40737840 | [insufficient_evidence] Prețul de vânzare pe unitate lipsește pentru DA40737840. | ✅ | stare și motiv corecte |
