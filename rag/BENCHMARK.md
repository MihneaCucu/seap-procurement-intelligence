# Alegerea modelului local pentru SEAP A4

## Ce măsurăm

Modelul alege care fapte deja verificate sunt cele mai relevante pentru o întrebare. Benchmarkul apelează selectorul Ollama direct, înainte ca Python să pună răspunsul determinist în față. Cifrele, ecuațiile și linkurile afișate în aplicație se verifică separat prin testele de integrare.

- **Date.** Două fișe SICAP verificate și o fișă cu total disponibil din exportul T3 2026. Toate modelele primesc același set de fapte. Pozițiile candidaților sunt rotite după o ordine fixă pentru fiecare întrebare.
- **Triere.** Opt întrebări în română pentru fiecare candidat. Cele patru modele care răspund valid la toate întrebările și obțin cele mai multe rezultate corecte pe primul loc trec în finală. La egalitate contează rezultatele din primele trei și apoi timpul median.
- **Finală.** Șaisprezece întrebări diferite de triere, pe aceleași fișe. Alegerea favorizează răspunsuri valide la toate întrebările, apoi *top 1*, *top 3* și timpul median.
- **Medii.** Apple M5 Pro, 24 GB, Ollama 0.40.16, CPU, context 4.096, temperatură zero și o singură inferență activă. Timpul de la apel până la răspuns include și încărcarea inițială a modelului. Pentru modelele multimodale am măsurat textul.
- **Metrici.** *Top 1* numără întrebările pentru care primul fapt este cel de referință. *Top 3* numără întrebările pentru care acesta apare în selecția de cel mult trei fapte. *Valid* cere lista de identificatori disponibili, fără dubluri. Mediană și p95 sunt calculate pe răspunsuri valide.
- **Interpretare.** Întrebările din finală sunt noi ca formulare, iar datele sunt aceleași. Scorurile descriu selecția de dovezi în pilotul SEAP A4. Evaluarea recuperării documentelor pe corpusul extins se face după integrarea cu căutarea.

[Catalogul modelelor Ollama](https://ollama.com/library) · [Ollama Structured Outputs](https://docs.ollama.com/capabilities/structured-outputs)

## Rezultatele trierii

Au fost încercate 16 modele. 15 au trecut toate cererile de triere cu o selecție validă.

| Model | Top 1 | Top 3 | Valide | Mediană | p95 |
|---|---:|---:|---:|---:|---:|
| Gemma 4 E4B (Q4_K_M) | 8/8 | 8/8 | 8/8 | 2.78 s | 5.91 s |
| Qwen3.5 4B (Q4_K_M) | 8/8 | 8/8 | 8/8 | 3.31 s | 5.20 s |
| Qwen3 4B Instruct 2507 (Q4_K_M) | 7/8 | 8/8 | 8/8 | 3.60 s | 5.60 s |
| Ministral 3 3B (Q4_K_M) | 7/8 | 7/8 | 8/8 | 2.96 s | 4.59 s |
| Mistral NeMo 12B (Q4_0) | 7/8 | 7/8 | 8/8 | 7.71 s | 12.24 s |
| Qwen3.5 9B (Q4_K_M) | 6/8 | 8/8 | 8/8 | 7.28 s | 11.20 s |
| Granite 4.2 3B (Q4_K_M) | 6/8 | 7/8 | 8/8 | 2.55 s | 3.73 s |
| Granite 4.2 8B (Q4_K_M) | 5/8 | 8/8 | 8/8 | 5.93 s | 9.41 s |
| Gemma 4 E2B (Q4_K_M) | 5/8 | 6/8 | 8/8 | 1.11 s | 2.58 s |
| Llama 3.1 8B (Q4_K_M) | 5/8 | 5/8 | 8/8 | 5.08 s | 8.48 s |
| Qwen3.5 2B (Q4_K_M) | 4/8 | 4/8 | 8/8 | 1.69 s | 2.59 s |
| Ministral 3 8B (Q4_K_M) | 3/8 | 6/8 | 8/8 | 6.84 s | 12.38 s |
| Gemma 3 4B (Q4_K_M) | 3/8 | 5/8 | 8/8 | 3.82 s | 5.38 s |
| Llama 3.2 3B (Q4_K_M) | 3/8 | 3/8 | 8/8 | 2.30 s | 3.92 s |
| Granite 4 3B (Q4_K_M) | 2/8 | 7/8 | 8/8 | 2.35 s | 3.74 s |
| DeepSeek-R1 7B (Q4_K_M) | 0/8 | 0/8 | 0/8 | — | — |

DeepSeek-R1 7B a returnat o selecție invalidă la prima întrebare cu configurația folosită. Runda pentru acel model s-a oprit acolo. Tagul oficial încercat pentru SmolLM3 a returnat HTTP 404. Qwen 4 35B a fost în afara configurației de test deoarece [pachetul Ollama de 36–37 GB](https://ollama.com/library/qwen4/tags) depășește cei 24 GB disponibili pe laptop.

## Finala și modelul ales

| Model | Top 1 | Top 3 | Valide | Mediană | p95 |
|---|---:|---:|---:|---:|---:|
| Gemma 4 E4B (Q4_K_M) | 13/16 | 15/16 | 16/16 | 2.77 s | 4.54 s |
| Qwen3.5 4B (Q4_K_M) | 13/16 | 15/16 | 16/16 | 3.42 s | 4.84 s |
| Qwen3 4B Instruct 2507 (Q4_K_M) | 12/16 | 16/16 | 16/16 | 3.53 s | 4.46 s |
| Ministral 3 3B (Q4_K_M) | 11/16 | 12/16 | 16/16 | 2.86 s | 3.86 s |

**Modelul recomandat este Gemma 4 E4B, Q4_K_M.** A obținut 13/16 pe primul loc și 15/16 în primele trei. Benchmarkul a făcut 185 apeluri locale în cele două runde.

### Unde a greșit modelul ales

- „Cât a costat un top la achiziția DA40892403?” → primul fapt a fost `DA40892403.amount_total`, iar referința a fost `DA40892403.sale_unit_price`.
- „Cat a costat fiecare top, conform vanzarii pentru da40953191?” → primul fapt a fost `comparison.DA40953191.total`, iar referința a fost `DA40953191.sale_unit_price`.
- „Dă-mi calculul pentru cei 23.900 RON, cu cantitatea și prețul pe top din fișă.” → primul fapt a fost `DA40892403.amount_total`, iar referința a fost `comparison.DA40892403.total`.

În aplicație, întrebările despre un câmp identificat explicit și calculele verificate rămân determinate de Python. La o comparație, prețul de catalog rămâne în detalii, iar modelul poate prioritiza fapte relevante despre vânzare, cantități și totaluri.

## Reproducere

Rulează `python3 -m rag.benchmark_local --suite screening MODEL...` pentru triere sau folosește `--suite final` pentru întrebările finale. Folosește `--ollama-cpu` pentru a reproduce modul CPU și `--output rezultate.json` pentru scoruri pe întrebări. Modelele trebuie să fie disponibile în instanța locală de Ollama. Tagurile, digesturile variantelor și rezultatele brute ale acestei rulări sunt în [benchmark-results.json](benchmark-results.json).
