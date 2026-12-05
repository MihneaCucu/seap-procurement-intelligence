# Predare pentru echipa SEAP

## Obiectivul componentei lui Mihnea

Pentru o întrebare în română și fișele găsite de căutare, `answer_question` produce o stare, un răspuns în română, valori comparabile și sursele fiecărui fapt numeric. Scenariul livrează comparația a două achiziții directe de hârtie A4 în RON, explică diferența dintre prețul pe top și valoarea totală și păstrează răspunsul disponibil când modelul local eșuează.

| Criteriu de acceptare | Rezultat verificabil |
|---|---|
| „Care a avut prețul mai mic pe top?” cu DA40892403 și DA40953191 | `ok`. 11,95 vs. 12,20 RON/top, diferență de 0,25 RON/top. Cantități 2.000 și 25 topuri, totaluri de 23.900 și 305 RON. Prețurile de vânzare trimit la SICAP, iar totalurile trimit la export. |
| „Cât a costat un top în DA40737840?” | `insufficient_evidence`. Exportul indică 800,50 RON în total. Câmpurile prețului și cantității sunt `null`. |
| Un DA explicit lipsește din rezultatele căutării | `no_match`. Explicația numește referința lipsă. |
| Fișele confirmă 80 g/m², iar întrebarea cere 75 g/m² | `needs_clarification`. Comparația nu desemnează o achiziție mai ieftină. |
| Ollama este oprit sau întoarce o selecție invalidă | `model_unavailable`. Rezultatul calculat, valorile și linkurile rămân disponibile. |

Extrasul de demo conține trei observații T3 2026. Dataset-v1 acoperă anii 2007–2025. Afirmațiile din demo se referă la fișele oferite de căutare și la prețurile publicate în surse. Regimul TVA al acestor prețuri rămâne neconfirmat.

## Ce face codul

1. **Primește fișele.** Căutarea aplică filtrele și ordonează candidații. Modulul verifică dacă apar toate referințele DA scrise explicit în întrebare.
2. **Verifică dovezile.** Un preț este afișabil când valoarea, moneda și unitatea au dovezi. Comparația cere același format, gramaj, ambalaj și preț de vânzare în RON/top. Titlul singur poate orienta căutarea. Comparabilitatea se bazează pe câmpurile verificate.
3. **Calculează în Python.** `Decimal` păstrează precizia. Același cod verifică dacă `cantitate × preț de vânzare = total` atunci când toate cele trei câmpuri sunt disponibile. Prețul de catalog rămâne un fapt distinct.
4. **Cere modelului să ordoneze evidența relevantă.** Ollama primește întrebarea și textele faptelor calculate deja. Schema permite cel mult trei identificatori existenți. Python validează răspunsul modelului și adaugă faptele selectate la răspunsul principal. Un câmp cerut explicit sau un calcul de total se rezolvă direct în Python. La o comparație de vânzare, prețurile de catalog rămân în detalii.
5. **Returnează structura pentru interfață.** Rezultatul numeric rămâne disponibil și dacă modelul este indisponibil. Evaluarea modelului măsoară selecția de dovezi, iar testele modulului măsoară calculele, stările și proveniența.

## Contract de integrare

| Responsabil | Ce folosește din predare | Ce conectează |
|---|---|---|
| Andrei, corpus | Fișele demonstrative `rag/tests/a4_pilot.jsonl` și `rag/tests/a4_export_only.jsonl` | Un rând per referință DA, cu sursele fiecărui câmp și versiunea extrasului. |
| Darius, căutare | Intrarea `retrieved_cards` și cazurile de acceptare | Până la cinci fișe relevante deja filtrate, plus filtrele efectiv aplicate pentru interfață. |
| Bogdan, Streamlit și evaluare | Structura `Answer`, comanda `--json` și cazurile de acceptare | Afișează starea și sursele și rulează aceleași cazuri prin interfață. |
| Mihnea, răspuns | `answer_question`, selectorul Ollama, testele și benchmarkul | Verifică legătura după ce ramurile corpusului, căutării și interfeței sunt disponibile. |

Fiecare fișă trimite `procurement_reference`, valorile și lista `evidence`. Trimite sumele și cantitățile drept șiruri zecimale cu punct și valorile necunoscute drept `null`. O dovadă are `id` unic, `url` HTTPS, `fields` cu numele câmpurilor susținute și, dacă sunt cunoscute, `kind`, `excerpt`, `resource_id`, `source_sheet`, `source_row_number` și `verified_at`. Păstrează `authority_name`, `title`, `transaction_date`, `date_basis` și `cpv_code` în fișa recuperată pentru afișare și filtre.

```python
from rag.answer import answer_question
from rag.ollama_selector import OllamaFactSelector

result = answer_question(
    question,
    retrieved_cards,
    intent="auto",
    select_facts=OllamaFactSelector(),
)
sources_by_id = {source.id: source for source in result.evidence}
```

Folosește `result.highlights` pentru răspunsul principal și `result.facts` pentru detalii. Tabelul numeric vine din `result.rows`, cu valori `Decimal`. Fiecare `fact.evidence_ids` se rezolvă prin `sources_by_id`. La `model_unavailable` afișează aceeași structură și mesajul din `result.explanation`. La `no_match` afișează explicația și un rezultat gol. Un rezultat `insufficient_evidence` poate avea rânduri și surse pentru valorile documentate, cum este totalul.

Pentru verificare automată, `--json` emite structura completă cu numerele ca șiruri zecimale și sursele ca liste. Poate fi folosită fără Ollama sau o cheie API.

```bash
python3 -m rag 'Care a avut prețul mai mic pe top?' --demo --json
python3 -m rag 'Cât a costat un top în DA40737840?' --demo --json
python3 -m unittest discover -s rag/tests -v
```

Comenzile pentru model și raportul de selecție se găsesc în [README](README.md). Pe o clonă nouă, verificarea deterministă folosește cele trei fișe din Git. Pentru verificarea interfeței cu date reale, echipa conectează extrasul versionat și afișează filtrele de căutare.
