# Modelul relațional al datelor SEAP

Cele 86 de resurse din `dataset-v1` sunt unificate local în DuckDB. [Raportul de calitate](dataset-status.md) prezintă volumul și regulile de selecție. Fișierul `physical-schema.sql` din directorul fiecărei construcții descrie tabelele fizice. Scripturile verifică relațiile dintre tabele și unicitatea identificatorilor.

[Schema SQL](../schema/data-model.sql) este prototipul SQLite al [exemplului cu 32 de rânduri](data-sample-normalized.json). Baza analitică folosește tipurile `DATE` și `DECIMAL` și include tabele suplimentare de proveniență și control.

## Entități și sensul lor

| Entitate | Cheie | Rol |
|---|---|---|
| `organizations` | `organization_id` | Instituții, firme și alți furnizori, după evaluarea datelor personale. Numele și identificatorii organizației sunt păstrați o singură dată după identificarea verificată. |
| `procurement_records` | `record_id` | O înregistrare din sursă, cu tip, referință, date și valoare. Referă autoritatea prin `authority_id`. |
| `procurement_suppliers` | `record_id` + `supplier_id` | Legătura dintre înregistrare și fiecare furnizor câștigător identificat explicit. |
| `cpv_categories` | `cpv_code` + `scheme_version` | Categoria CPV. Versiunea este `unknown` până la verificare; eticheta originală rămâne pe înregistrare. |
| `procurement_items` | `item_id` | Produse/servicii individuale documentate, cu cantitate, unitate și eventual preț unitar. |
| `source_resources` | `source_resource_id` | Fișierul de origine, pachetul, URL-ul, licența și perioada exportului. |
| `bnr_exchange_rates` | `rate_id` | Curs oficial BNR pentru o valută și o dată, cu multiplicator și URL-ul arhivei. |
| `currency_conversions` | `conversion_id` | Conversie la data achiziției, cu valoare de origine, rezultat, baza datei și referințe către cursurile BNR. |

„Autoritate contractantă” înseamnă organizația care cumpără. Nu deducem că este și beneficiarul final al bunurilor. „Furnizor câștigător” este un rol într-o anumită înregistrare. Aceeași organizație poate cumpăra și furniza în înregistrări diferite; de aceea firmele și instituțiile folosesc aceeași entitate `organizations`. În interfață pot exista liste distincte de autorități și furnizori, obținute din relațiile lor cu achizițiile.

## Relații

```mermaid
erDiagram
    SOURCE_RESOURCES ||--o{ PROCUREMENT_RECORDS : contains
    ORGANIZATIONS o|--o{ PROCUREMENT_RECORDS : contracting_authority
    CPV_CATEGORIES o|--o{ PROCUREMENT_RECORDS : classifies
    PROCUREMENT_RECORDS ||--o{ PROCUREMENT_SUPPLIERS : has_winning_suppliers
    ORGANIZATIONS ||--o{ PROCUREMENT_SUPPLIERS : winning_supplier
    PROCUREMENT_RECORDS ||--o{ PROCUREMENT_ITEMS : has_items
    PROCUREMENT_RECORDS ||--o{ CURRENCY_CONVERSIONS : has_conversions
    BNR_EXCHANGE_RATES o|--o{ CURRENCY_CONVERSIONS : source_currency_rate
    BNR_EXCHANGE_RATES o|--o{ CURRENCY_CONVERSIONS : target_currency_rate
```

O sursă poate avea multe înregistrări. O înregistrare are cel mult o autoritate identificată și cel mult un CPV principal, dar poate avea mai mulți furnizori sau mai multe poziții când sursa confirmă acest lucru. Lipsa unei legături înseamnă informație indisponibilă ori omisă, nu absența economică a unui furnizor.

## Câmpuri și maparea schemei anterioare

Cheile și restricțiile complete sunt în SQL. `PK` este identificatorul entității; `FK` este referința către altă entitate.

| Câmp anterior din CSV | Destinație relațională |
|---|---|
| `source_year` | `source_resources.source_year` |
| `source_period` | `source_resources.source_period` |
| `source_resource_id` | `source_resources.source_resource_id`, referit prin FK din `procurement_records` |
| `source_file` | `source_resources.source_file` |
| `contracting_authority` | `organizations.name`, referită prin `procurement_records.authority_id`; forma din sursă în `authority_name_source` |
| `authority_county` | `organizations.county`, doar după verificare |
| `record_type` | `procurement_records.record_type` |
| `procurement_reference` | `procurement_records.procurement_reference` |
| `published_at` | Textul actual în `published_at_source`; valoarea normalizată în `published_at` după validare |
| `contract_or_completion_date` | Textul actual în `contract_or_completion_date_source`; după verificarea sensului în `contract_date` sau `completion_date` |
| `title` | `procurement_records.title` |
| `cpv_code` | `procurement_records.cpv_code` + `cpv_scheme_version`, FK către `cpv_categories` |
| `cpv_label` | `procurement_records.cpv_label_source`; `canonical_label` în CPV numai după verificare |
| `contract_type` | `procurement_records.contract_type` |
| `procedure_type` | `procurement_records.procedure_type` |
| `number_of_offers` | `procurement_records.number_of_offers` |
| `supplier_name` | `organizations.name` + `procurement_suppliers.supplier_name_source`, numai după evaluarea datelor personale |
| `supplier_identifier` | `organizations.identifier`, numai după evaluarea datelor personale |
| `amount_source` | `procurement_records.amount_source`; valoare decimală validată în `amount_decimal` |
| `currency_source` | `procurement_records.currency_source` |
| `amount_eur` | `currency_conversions.converted_amount`, pentru `target_currency = 'EUR'`, cu metoda și cursul documentate |
| `quantity` | `procurement_items.quantity`, când poziția este documentată |
| `quantity_unit` | `procurement_items.quantity_unit` |

Câmpurile noi includ `organization_id`, `identity_status`, cheile legăturilor, prețul unitar și referința dovezii pentru o poziție. ID-urile interne nu sunt CUI-uri și nu înseamnă că identitatea a fost verificată. `source_sheet` și `source_row_number` sunt prevăzute pentru localizarea exactă în sursă; în exemplul derivat din CSV rămân necunoscute, deoarece CSV-ul anterior nu le include.

## Reguli de modelare

- În `dataset-v1`, `record_id` este digestul SHA-256, în hexazecimal, al textului UTF-8 `source_resource_id:parsed_file_row_number`. Poziția din fișierul Parquet începe de la zero. Schimbarea ordinii la import poate schimba identificatorii. Referința achiziției se poate repeta.
- `source_row_number` începe de la 1 în fiecare foaie din import. Această poziție trebuie corelată cu antetele și rândurile omise la parsare înainte să fie folosită drept număr de rând în fișierul Excel.
- `source_fingerprint` descrie câmpurile originale ale rândului importat. Pentru amprente identice păstrăm în analiză rândul cu cel mai mic `record_id` în ordine lexicografică și marcăm celelalte rânduri prin `exact_duplicate_of`.
- Rezolvarea identității organizațiilor trebuie făcută folosind identificatori verificați, țară și dovezi. Nu reunim organizații doar fiindcă numele lor seamănă. În exemplul de 32 de rânduri există câte o organizație provizorie pentru fiecare autoritate. În baza completă, identificatorii românești sunt normalizați sintactic și folosiți drept chei candidate, iar potrivirile fără țară certă cer identificator și nume exact; toate identitățile rămân `unresolved` până la verificarea externă.
- O firmă câștigătoare se leagă prin `procurement_suppliers`. Nu împărțim automat denumirile de asocieri în firme individuale. Nu avem o entitate „persoană publică” populată fără surse și relații verificate.
- Categoria CPV nu reprezintă automat un produs individual. Nu creăm poziții și cantități dintr-un titlu sau din codul CPV. Nu atribuim valoarea totală ca preț unitar.
- Păstrăm textul importat al sumei și îl convertim în DuckDB la `DECIMAL(28,6)` atunci când formatul este recunoscut. O valoare neinterpretabilă rămâne `NULL`. Pentru datele cu bare oblice, registrul de proveniență reține convenția identificată în fiecare câmp al fiecărui fișier.
- Totalurile financiare se calculează din `procurement_records`, cu tratarea suprapunerilor și a duplicatelor. O unire cu mai mulți furnizori sau mai multe poziții poate multiplica rândurile; nu însumăm repetat valoarea contractului după o astfel de unire.
- Publicarea organizațiilor și a câmpurilor text respectă planul privind datele personale din propunere. În exemplul public nu există furnizori identificați, poziții, cursuri sau conversii monetare inventate.

## Conversia la cursul BNR din data achiziției

`scripts/download_bnr.py` descarcă [arhivele XML BNR](https://www.bnr.ro/23988-cursurile-pietei-valutare-in-format-xml). `scripts/enrich_bnr.py` verifică amprentele fișierelor și aplică regulile de conversie. [Raportul de calitate](dataset-status.md) indică numărul de cursuri și rezultatele conversiilor.

### Regula `bnr_date_or_previous_max7_v1`

1. Pentru contracte publicate și subsecvente folosim `contract_date`. Pentru achizițiile directe folosim prima dată disponibilă în ordinea `award_date`, `completion_date`, `contract_date`. Câmpul `date_basis` documentează alegerea pentru înregistrările eligibile. Data anunțului și trimestrul exportului nu înlocuiesc data tranzacției.
2. Selectăm cursul BNR publicat pentru data respectivă. Dacă în acea zi nu există cotație, folosim ultima cotație anterioară disponibilă în arhiva completă. Limităm reportarea cursului la 7 zile calendaristice; dacă nu există o cotație suficient de recentă, nu calculăm conversia. Păstrăm separat `transaction_date` și `bnr_exchange_rates.rate_date`; nu folosim un curs ulterior. La început de an verificăm și arhiva anului precedent.
3. Dacă data achiziției, moneda sau valoarea nu pot fi validate, ori arhiva necesară lipsește, nu producem conversia și raportăm motivul. Lipsa unei arhive nu se tratează automat ca zi fără cotație.
4. În `bnr_exchange_rates` păstrăm `currency`, `rate_date`, `rate_value`, `unit_multiplier` și `source_url`. O rată este reutilizată de toate conversiile relevante. Cotația reprezintă `rate_value` RON pentru `unit_multiplier` unități de valută; la calcule o raportăm la o unitate. Pentru RON valoarea de referință este 1 și nu se creează o cotație artificială.
5. În `currency_conversions` păstrăm data achiziției, câmpul din care vine, suma și moneda de origine, moneda țintă, rezultatul și FK-urile către cursurile folosite. La RON → EUR folosim numai `target_rate_id`; la alte valute avem și `base_rate_id`. Monedele și datele ratelor trebuie verificate la transformare, pe lângă validarea FK-urilor.
6. Formula este `valoare_țintă = valoare_origine × curs_RON_pe_unitate_origine / curs_RON_pe_unitate_țintă`. Pentru lei, `valoare_EUR = valoare_RON / curs_EUR`. Folosim `Decimal` și rotunjim la șase zecimale cu `ROUND_HALF_EVEN`.

Conversia este o convenție de analiză. Cursul efectiv folosit la plata unui contract și momentul din zi în care a fost disponibilă cotația nu pot fi deduse din această regulă.

### Reproducerea versiunii private

La realizarea `dataset-v1`, prima etapă a folosit arhivele BNR disponibile până la sfârșitul anului 2025. După adăugarea arhivei din 2026 s-au completat doar conversiile lipsă. Astfel, pentru 243 de achiziții din exporturile pe 2025 cu data finalizării între 5 și 7 ianuarie 2026, versiunea privată păstrează cursul din 31 decembrie 2025. Acesta respectă limita de șapte zile, însă arhiva completă oferă o cotație mai recentă, din 5 ianuarie.

Pentru analiza cu toate cursurile eligibile folosim comanda implicită. Pentru [reproducerea exactă a versiunii private](../README.md#rebuild-dataset-v1-locally), opțiunea `--replay-dataset-v1` păstrează rezultatul primei etape atunci când ambele cursuri necesare erau disponibile. Când prima etapă nu permitea conversia, alegem cursurile din arhiva completă. Raportul `bnr_report.json` înregistrează modul și numărul conversiilor afectate. Sumele originale în lei rămân identice.

## Exemplu reproductibil

```bash
python scripts/build_normalized_sample.py
```

Scriptul folosește numai biblioteca standard Python. Citește cele 32 de rânduri din `docs/data-sample.csv`, verifică sursele față de manifest, încarcă entitățile în SQLite în memorie, verifică FK-urile și reconstruiește prin unire autoritatea, valoarea și fișierul de origine. Rezultatul JSON conține 4 surse, 32 de organizații provizorii, 31 de coduri CPV cu versiune necunoscută și 32 de înregistrări. Celelalte patru tabele sunt goale pentru că eșantionul nu oferă datele necesare.

Identificatorii `sample-org-...` și `sample-record-...` apar doar în acest exemplu. Ei depind de ordinea din CSV și sunt independenți de identificatorii din baza DuckDB.

CSV-ul rămâne un eșantion tabelar pentru checkpoint. Modelul final este relațional; aplicația și modelele ML pot primi vederi tabelare construite prin unirea entităților.

## Verificări externe și vederi rafinate

Rezultatele verificărilor se păstrează în `organization_registry_checks`, `organization_resolution_map`, `cpv_reference`, `cpv_validation`, `privacy_record_checks`, `approximate_duplicate_candidates` și `duplicate_record_flags`. Harta de corespondență a organizațiilor poate conține nume și identificatori. Accesul rămâne limitat la echipă.

`organizations_canonical` grupează doar identitățile susținute de registru, păstrând restul separat. Vederea `procurement_analysis_refined` exclude copiile originale ale câmpurilor libere, ascunde textele marcate și poate folosi coduri CPV derivate din denumiri oficiale unice. `supplier_analysis_screened` ascunde identitățile neclare și formele de persoane fizice; `procurement_records_ml_v2` cere un context CPV verificabil și absența semnalelor în text. Aceste vederi sunt pentru lucru intern și nu certifică anonimizarea completă.

[Raportul de verificare](refinement-report.md) indică pragurile și rezultatele. O pereche candidată semnalează o posibilă dublură pentru analiză manuală. Sistemul nu elimină automat aceste perechi.
