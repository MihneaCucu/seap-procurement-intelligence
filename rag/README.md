# Răspunsul RAG pentru demo-ul A4

Modulul transformă fișele recuperate în răspunsuri cu valori verificabile și linkuri către surse. Calculează în Python prețul de vânzare mai mic, diferența pe top și, când raportul este întreg, raportul cantităților. Prețurile de catalog și de vânzare apar ca fapte distincte.

Pentru integrare și criteriile de acceptare, vezi [predarea către echipă](HANDOFF.md).

## Demo local

Rulează din rădăcina proiectului cu Python 3.11 sau mai nou.

```bash
python3 -m rag 'Care a avut prețul mai mic pe top și ce explică diferența dintre totaluri?' --demo
python3 -m rag 'Cât a costat un top în DA40737840?' --demo --json
python3 -m rag 'Compară DA00000000 cu DA40892403 la prețul pe top.' --demo
python3 -m unittest discover -s rag/tests -v
```

Prima comandă compară **11,95 cu 12,20 RON/top** și arată că **DA40892403** are prețul afișat cu **0,25 RON/top** mai mic. Cantitatea sa de **2.000 topuri** este de **80 de ori** mai mare decât cele **25 de topuri** din DA40953191. Valorile sunt cele afișate în SICAP și în exportul SEAP. Fișele din acest extras nu precizează regimul TVA.

A doua comandă folosește un caz real din exportul T3 2026, DA40737840, Sheet1, rândul 2394. Afișează totalul de **800,50 RON** și arată că dosarul de demo nu documentează cantitatea cumpărată sau prețul de vânzare pe top. Cele 500 de coli din titlu sunt dimensiunea ambalajului.

`--demo` folosește cele două fișe SICAP verificate pentru întrebările generale și adaugă exemplul din export la căutarea după un DA explicit. `--cards extras.jsonl` primește fișele deja recuperate de căutarea echipei. Formatul fișelor de test este același cu cel folosit la integrare.

## Interfața pentru integrare

```python
from rag.answer import answer_question

answer = answer_question(question, retrieved_cards, intent="auto")
```

- `retrieved_cards` este lista de fișe întoarsă de etapa de căutare după aplicarea filtrelor. Modulul citește referința DA, sumele, moneda, cantitatea, unitatea, specificațiile și dovezile. Păstrați sumele și cantitățile ca șiruri zecimale cu punct, iar câmpurile absente ca `null`.
- Fiecare dovadă oferă `id`, `url` HTTPS și lista `fields`. ID-urile trebuie să fie unice între fișele unui răspuns. Mapați specificațiile la surse doar când au fost confirmate. Pentru achizițiile comparabile din acest demo folosiți `RON` și unitatea canonică `top`.
- Terminalul folosește implicit `auto`. Integrarea poate cere `auto` pentru întrebările demo în română sau poate fixa intenția prin `lookup`, `unit_price`, `catalog_price`, `total`, `explain_total`, `quantity` și `compare`. Modul automat compară prețuri de vânzare pe top și cere precizarea bazei când întrebarea spune doar „care e mai ieftin?”. Referințele DA scrise în întrebare sunt obligatorii în rezultatele recuperate.
- Folosiți `Answer.highlights` pentru răspunsul principal și `Answer.facts` pentru detalii. Pentru o comparație cu două fișe complete, răspunsul principal include ambele înmulțiri cantitate × preț. Dovezile păstrează `kind`, `excerpt`, `resource_id`, `source_sheet`, `source_row_number` și `verified_at` când acestea sunt prezente în fișă.
- `--json` scrie structura de răspuns în format JSON. Valorile zecimale sunt șiruri și câmpurile absente rămân `null`.
- `Answer` întoarce o stare, explicația, rândurile cu valori `Decimal`, faptele afișabile și dovezile citate. Interfața poate popula tabelul din `rows` și poate lega fiecare `Fact.evidence_ids` la `Answer.evidence`. Un total documentat rămâne disponibil dacă prețul unitar lipsește.

## Verificare la integrarea cu echipa

| Caz de integrat | Rezultat așteptat |
|---|---|
| „Care a avut prețul mai mic pe top?” pe ambele fișe | `ok`, diferență de 0,25 lei/top și citări atât pentru prețurile unitare, cât și pentru cele două totaluri. |
| Comparație de hârtie de 75 g/m² când fișele confirmă 80 g/m² | `needs_clarification`, fără a afirma care achiziție este mai ieftină. |
| Cerere pentru un DA absent din rezultatele căutării | `no_match` cu referința lipsă, fără valori atribuite unui alt DA. |
| Preț unitar cerut pentru o fișă care are doar dovada din export | `insufficient_evidence`, cu valoarea totală disponibilă în detalii. |
| „Prețul pe top include TVA?” | `insufficient_evidence`. Fișele pilotului nu confirmă tratamentul TVA. |
| Apel la model cu eroare sau ID inventat | `model_unavailable`, cu aceleași calcule și surse locale. |

Verificați aceste cazuri din interfață când corpusul și căutarea echipei sunt conectate. Cazul DA40737840 este disponibil pentru testarea de la un capăt la celălalt a dovezii incomplete.

## Model local cu Ollama

Folosiți [Ollama](https://ollama.com/download) pe calculatorul de prezentare. Cu serverul local pornit, descărcați modelul o singură dată. Demo-ul local folosește API-ul de pe `127.0.0.1`.

```bash
ollama pull qwen3.5:4b
python3 -m rag 'Care a avut prețul mai mic pe top și ce explică diferența dintre totaluri?' --demo --ollama
```

`--ollama MODEL` permite testarea altui model descărcat. Modelul primește întrebarea și textele faptelor validate și selectează cel mult trei numere de fapte prin [Structured Outputs](https://docs.ollama.com/capabilities/structured-outputs). Modulul afișează cifrele, calculele și sursele din datele structurate. Dacă serverul sau modelul este indisponibil, `model_unavailable` păstrează răspunsul calculat local. Comanda fără `--ollama` folosește același răspuns determinist.

```python
from rag.answer import answer_question
from rag.ollama_selector import OllamaFactSelector

answer = answer_question(
    question, retrieved_cards, intent="auto", select_facts=OllamaFactSelector()
)
```

Testul local de selecție poate fi repetat cu `python3 -m rag.benchmark_local llama3.2:3b qwen3.5:4b`. Folosește șase întrebări și măsoară dacă modelul a ales faptul de referință, înainte de prioritizarea făcută în Python.

### Alegerea modelului

Am măsurat selecția brută pe 6 întrebări în română, pe un Apple M5 Pro cu 24 GB, folosind CPU, context de 4.096 și temperatură zero. Timpul median include cererea inițială care încarcă modelul. Rezultatele acoperă cele două fișe comparabile din demo.

| Model | Fapt corect pe locul 1 | Fapt corect în primele 3 | Selecții valide | Timp median |
|---|---:|---:|---:|---:|
| Qwen3.5 4B, GGUF Q4_K_M | **5/6** | **6/6** | 6/6 | 3,17 s |
| Mistral NeMo | 4/6 | 5/6 | 6/6 | 6,48 s |
| Llama 3.2 3B | 1/6 | 3/6 | 6/6 | 1,90 s |

Varianta Qwen testată a fost importată local sub numele `seap-qwen3.5:4b`. La întrebarea despre costul unui top din DA40953191 a pus calculul totalului înaintea faptului cu prețul de vânzare. Calculul conținea prețul corect, iar răspunsul determinist a afișat explicit prețul pe top.

### Rulare cu modelul deja pregătit pe laptopul de demo

Rulează din rădăcina repo-ului:

```bash
bash rag/run_local_demo.sh
bash rag/run_local_demo.sh 'Cât a costat un top în DA40737840?'
```

Scriptul folosește modelul `seap-qwen3.5:4b` din folderul local `../seap-local-models`. Dacă portul 11438 este liber, pornește Ollama nativ, așteaptă să răspundă și închide procesul pornit de script după întrebare. Dacă Ollama rulează deja pe port, îl folosește. Modelul rulează pe CPU în configurația verificată. Demo-ul afișează răspunsul determinist dacă serviciul lipsește. Pentru o altă configurație locală, folosește `SEAP_OLLAMA_MODELS`, `SEAP_OLLAMA_MODEL` și `SEAP_OLLAMA_PORT`.
