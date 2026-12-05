# Răspunsul RAG pentru demo-ul A4

Modulul transformă fișele recuperate în răspunsuri cu valori verificabile și linkuri către surse. Calculează în Python prețul de vânzare mai mic, diferența pe top și, când raportul este întreg, raportul cantităților. Prețurile de catalog și de vânzare apar ca fapte distincte.

## Probă locală

Rulează din rădăcina proiectului cu Python 3.11 sau mai nou.

```bash
python3 -m rag 'Care a avut prețul mai mic pe top și ce explică diferența dintre totaluri?' \
  --cards rag/tests/a4_pilot.jsonl

python3 -m rag 'Care este prețul de vânzare pe top?' \
  --cards rag/tests/a4_pilot.jsonl --da DA40953191

python3 -m rag 'Compară DA00000000 cu DA40892403 la prețul pe top.' \
  --cards rag/tests/a4_pilot.jsonl

python3 -m unittest discover -s rag/tests -v
```

Prima comandă compară **11,95 cu 12,20 RON/top** și arată că **DA40892403** are prețul afișat cu **0,25 RON/top** mai mic. Cantitatea sa de **2.000 topuri** este de **80 de ori** mai mare decât cele **25 de topuri** din DA40953191. Valorile sunt cele afișate în SICAP și în exportul SEAP. Fișele din acest extras nu precizează regimul TVA.

`rag/tests/a4_pilot.jsonl` conține două exemple publice din achizițiile directe T3 2026, verificate anterior în pilot. ID-urile cu prefixul `fixture:` sunt locale testelor. Corpusul de prezentare va veni de la etapa de extragere a echipei. Cazul fără dovadă unitară se verifică prin testul care simulează o fișă disponibilă doar în export.

## Interfața pentru integrare

```python
from rag.answer import answer_question

answer = answer_question(question, retrieved_cards, intent="auto")
```

- `retrieved_cards` este lista de fișe întoarsă de etapa de căutare după aplicarea filtrelor. Modulul citește referința DA, sumele, moneda, cantitatea, unitatea, specificațiile și dovezile. Păstrați sumele și cantitățile ca șiruri zecimale cu punct, iar câmpurile absente ca `null`.
- Fiecare dovadă oferă `id`, `url` HTTPS și lista `fields`. ID-urile trebuie să fie unice între fișele unui răspuns. Mapați specificațiile la surse doar când au fost confirmate. Pentru achizițiile comparabile din acest demo folosiți `RON` și unitatea canonică `top`.
- Terminalul folosește implicit `auto`. Integrarea poate cere `auto` pentru întrebările demo în română sau poate fixa intenția prin `lookup`, `unit_price`, `catalog_price`, `total`, `quantity` și `compare`. Modul automat compară prețuri de vânzare pe top și cere precizarea bazei când întrebarea spune doar „care e mai ieftin?”. Referințele DA scrise în întrebare sunt obligatorii în rezultatele recuperate.
- Folosiți `Answer.highlights` pentru răspunsul principal și `Answer.facts` pentru detalii. Pentru o comparație cu două fișe complete, răspunsul principal include ambele înmulțiri cantitate × preț. Dovezile păstrează `kind`, `excerpt` și `resource_id` când acestea sunt prezente în fișă.
- `Answer` întoarce o stare, explicația, rândurile cu valori `Decimal`, faptele afișabile și dovezile citate. Interfața poate popula tabelul din `rows` și poate lega fiecare `Fact.evidence_ids` la `Answer.evidence`. Un total documentat rămâne disponibil dacă prețul unitar lipsește.

## Verificare la integrarea cu echipa

| Caz de integrat | Rezultat așteptat |
|---|---|
| „Care a avut prețul mai mic pe top?” pe ambele fișe | `ok`, diferență de 0,25 lei/top și citări atât pentru prețurile unitare, cât și pentru cele două totaluri. |
| Cerere pentru un DA absent din rezultatele căutării | `no_match` cu referința lipsă, fără valori atribuite unui alt DA. |
| Preț unitar cerut pentru o fișă care are doar dovada din export | `insufficient_evidence`, cu valoarea totală disponibilă în detalii. |
| „Prețul pe top include TVA?” | `insufficient_evidence`. Fișele pilotului nu confirmă tratamentul TVA. |
| Apel la model cu eroare sau ID inventat | `model_unavailable`, cu aceleași calcule și surse locale. |

Verificați aceste cazuri din interfață când corpusul și căutarea echipei sunt conectate. Pentru cazul cu preț unitar lipsă folosiți o fișă reală din extrasul echipei.

## Model opțional

Pentru a prioritiza faptele prin OpenAI, configurează `OPENAI_API_KEY` și `OPENAI_MODEL` în mediul local. Alege un model disponibil în cont cu suport pentru Structured Outputs. Adaugă `--openai` la prima comandă. Apelul trimite întrebarea și textele faptelor validate. Modelul selectează ID-uri, iar aplicația afișează textele, cifrele și linkurile calculate local. Dacă serviciul este indisponibil sau returnează ID-uri invalide, rezultatul local rămâne disponibil cu starea `model_unavailable`.

[Documentația OpenAI Responses API](https://developers.openai.com/api/reference/resources/responses/methods/create)
