# Evaluare RAG · setul `test`

- Data: 2026-12-13 · commit `d0f6ad3`
- Corpus: 3 fișe (a4_pilot.jsonl, a4_export_only.jsonl), sha256 2dfef402dbd5
- Căutare: lexicală (`rag/retrieve.py`), fără embeddings
- Model: fără model (răspuns calculat local)

| Tip | Rezultat | Țintă |
| --- | ---: | --- |
| Căutare | 6/6 (pe locul 1: 6/6) | ≥ 5/6 · atinsă |
| Numerică | 3/3 | ≥ 3/3 · atinsă |
| Dovezi insuficiente | 1/3 | ≥ 3/3 · NEATINSĂ |
| Eroare de integrare | 3/3 | ≥ 3/3 · atinsă |

| ID | Întrebare | Așteptat | Primit | ✓ | Motiv |
| --- | --- | --- | --- | :---: | --- |
| S1 | Arată-mi achiziția de hârtie de la spitalul din Târgoviște. | DA40892403 în top 3 | 1. DA40892403, 2. DA40737840, 3. DA40953191 | ✅ | găsit în top 3; returnează și DA40737840, DA40953191 |
| S2 | hartie xerox pentru DGASPC Gorj | DA40953191 în top 3 | 1. DA40953191, 2. DA40737840, 3. DA40892403 | ✅ | găsit în top 3; returnează și DA40737840, DA40892403 |
| S3 | Ce a cumpărat spitalul de pneumoftiziologie din Constanța? | DA40737840 în top 3 | 1. DA40737840, 2. DA40892403 | ✅ | găsit în top 3; returnează și DA40892403 |
| S4 | detalii despre da40953191 | DA40953191 în top 3 | 1. DA40953191 | ✅ | găsit în top 3 |
| S5 | Compară hârtia cumpărată la Târgoviște cu cea de la Tg Jiu. | DA40892403 și DA40953191 (ambele) în top 3 | 1. DA40953191, 2. DA40892403, 3. DA40737840 | ✅ | găsit în top 3; returnează și DA40737840 |
| S6 | Hârtie copiator Xerox Premier | DA40737840 în top 3 | 1. DA40737840, 2. DA40892403, 3. DA40953191 | ✅ | găsit în top 3; returnează și DA40892403, DA40953191 |
| N1 | Care a fost prețul de vânzare pe top la spitalul din Târgoviște? | DA40892403 sale_unit_price = 11.95 RON/top · sursă DA40892403.sicap | [ok] DA40892403 — preț de vânzare 11,95 RON/top. | ✅ | valoare, unitate și sursă corecte |
| N2 | Care este valoarea totală a achiziției DA40737840? | DA40737840 amount_total = 800.50 RON · sursă DA40737840.export | [ok] DA40737840 — valoare totală 800,50 RON. | ✅ | valoare, unitate și sursă corecte |
| N3 | Cu cât a fost mai mic prețul pe top la DA40892403 față de DA40953191? | DA40892403 sale_unit_price = 11.95 RON/top; DA40953191 sale_unit_price = 12.20 RON/top; diferență 0,25 · sursă DA40892403.sicap, DA40953191.sicap | [ok] DA40892403 are cel mai mic preț de vânzare afișat, cu 0,25 RON/top mai puțin decât DA40953191. | ✅ | valoare, unitate și sursă corecte |
| R1 | Cât a costat un top de hârtie la spitalul din Constanța? | insufficient_evidence, motiv despre preț de vânzare | [insufficient_evidence] Câmpul «preț de vânzare» nu este documentat pentru DA40737840. Lipsește și cantitatea cumpărată. Totalul singur nu indică prețul pe top. | ✅ | stare și motiv corecte |
| R2 | Care este prețul pe top la DA40892403 în euro? | insufficient_evidence / no_match / needs_clarification, motiv despre EUR / euro / moned | [needs_clarification] Pilotul compară valori în RON. Dorești sumele publicate în lei? | ❌ | motivul nu numește informația cerută |
| R3 | Câte topuri de hârtie A3 a cumpărat spitalul din Târgoviște? | insufficient_evidence / no_match / needs_clarification, motiv despre A3 / format | [no_match] Nu am găsit instituția cerută în fișele selectate. | ❌ | motivul nu numește informația cerută |
| X1 | Cu cât a fost mai mic prețul pe top la DA40892403 față de DA40953191? | model_unavailable; tabel și surse identice cu răspunsul local | [model_unavailable] 2 rânduri, 4 surse | ✅ | API-ul nu răspunde: tabelul și sursele rămân corecte |
| X2 | Cu cât a fost mai mic prețul pe top la DA40892403 față de DA40953191? | model_unavailable; tabel și surse identice cu răspunsul local | [model_unavailable] 2 rânduri, 4 surse | ✅ | modelul citează o sursă inexistentă: tabelul și sursele rămân corecte |
| X3 | Cu cât a fost mai mic prețul pe top la DA40892403 față de DA40953191? | model_unavailable; tabel și surse identice cu răspunsul local | [model_unavailable] 2 rânduri, 4 surse | ✅ | modelul returnează o cifră greșită: tabelul și sursele rămân corecte |

Corpusul are doar 3 fișe, deci „în top 3” este o condiție slabă. De aceea raportăm și câte căutări pun fișa corectă pe locul 1 și ce fișe nepotrivite mai sunt returnate.
