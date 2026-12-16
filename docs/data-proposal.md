# Propunere de dataset: achiziții publice SEAP din România, 2007–2025

## 1. De ce acest dataset?

Echipa a reunit exporturile SEAP într-o schemă comună pentru a compara achiziții din ani diferiți și a urmări fiecare valoare până la sursă. Denumirile coloanelor, formatele datelor și semnificația unor câmpuri diferă între exporturi. Modelul păstrează proveniența și permite analiza după autoritate, tipul achiziției, categorie CPV și valoare.

Cele **86 de resurse** din `dataset-v1` conțin **20.412.240 de rânduri**. Dintre acestea, 16.224.190 descriu achiziții directe, 4.082.601 contracte publicate și 105.449 contracte subsecvente. După aplicarea regulilor de calitate, 19.848.616 de rânduri rămân eligibile pentru analiza valorilor. Aceeași achiziție economică poate apărea în mai multe publicări. [Raportul de calitate](dataset-status.md) explică selecția.

## 2. Surse și acoperire

Datele de achiziții provin din portalul oficial [data.gov.ro](https://data.gov.ro/), prin 11 pachete, inclusiv [Achiziții publice 2025](https://data.gov.ro/dataset/achizitii-publice-2025), [2023](https://data.gov.ro/dataset/achizitii-publice-2023), [2016](https://data.gov.ro/dataset/achizitii-publice-2016) și [contracte istorice 2007–2015](https://data.gov.ro/dataset/achizitii-publice-2007-2016-contracte6). Resursele însumează aproximativ **7,67 GB în formatele publicate** și **1,59 GB în Parquet-urile importului inițial**. Licențele declarate în portal sunt **CC BY 4.0** pentru pachetele 2021–2025 și **OGL-ROU-1.0** pentru pachetele mai vechi. Lista resurselor, URL-urile și licențele folosite sunt consemnate în [manifestul surselor](../data/source_manifest.json).

| Perioadă | Date importate | Granularitatea exporturilor |
|---|---|---|
| 2007–2011 | Contracte publicate | anual |
| 2012–2015 | Contracte publicate | semestre |
| 2016 | Contracte și contracte subsecvente | semestre |
| 2017 | Contracte și contracte subsecvente | trimestre |
| 2018 | Contracte trimestriale; contracte subsecvente pentru T1 | trimestre, acoperire incompletă la subsecvente |
| 2019–2025 | Contracte publicate și achiziții directe | trimestre |

Arhivele XML ale BNR furnizează cursurile de schimb. Nomenclatoarele CPV și registrul ONRC din 19 octombrie 2026 susțin [verificările suplimentare](refinement-report.md). Aceste repere externe nu extind perioada achizițiilor din `dataset-v1`. Extinderea cu achiziții din 2026 este separată.

## 3. Date cu caracter personal

Câmpurile libere pot include nume, date de contact, adrese și identificatori ai persoanelor fizice. Regulile automate semnalează tipare de risc, dar pot omite persoane sau pot marca texte fără date personale.

Vederile folosite de echipă ascund textul marcat și limitează afișarea furnizorilor la potriviri susținute cu persoane juridice. Fișierele originale, baza completă și harta de corespondență a organizațiilor pot conține informații identificabile și rămân private. Rapoartele publice prezintă rezultate agregate. Eșantionul de 32 de rânduri, verificat separat, omite numele și CUI-urile furnizorilor și CUI-urile autorităților.

## 4. Schema relațională pentru setul final

Modelul relațional păstrează câte o înregistrare pentru fiecare rând importat. Organizațiile pot avea rolul de autoritate contractantă sau de furnizor în funcție de înregistrare. Legătura cu sursa se păstrează și pentru rândurile excluse din analiză.

| Entitate | Cheie | Câmpuri și relații principale |
|---|---|---|
| `organizations` | `organization_id` | Nume, identificator verificat când poate fi publicat, județ și statutul identificării |
| `procurement_records` | `record_id` | `authority_id`, tip, referință, titlu, date, valoare, monedă, CPV și `source_resource_id` |
| `procurement_suppliers` | `record_id`, `supplier_id` | Leagă achizițiile de organizațiile câștigătoare |
| `cpv_categories` | `cpv_code`, `scheme_version` | Categoria CPV; versiunea rămâne necunoscută până la verificare |
| `procurement_items` | `item_id` | `record_id`, descriere, cantitate, unitate, preț unitar și dovada din sursă |
| `source_resources` | `source_resource_id` | Fișier, URL, licență, an și perioadă de export |
| `bnr_exchange_rates` | `rate_id` | Valută, data cursului oficial BNR, cotație, multiplicator și sursă |
| `currency_conversions` | `conversion_id` | `record_id`, data achiziției și baza ei, valoare de origine, rezultat și referințe către cursurile BNR |

O autoritate poate avea multe achiziții; o achiziție poate avea mai mulți furnizori și mai multe poziții, când sursa le identifică. Cantitățile și datele lipsă rămân necompletate. Beneficiarul final nu este dedus din autoritatea contractantă. Modelul detaliat, diagrama și tipurile câmpurilor sunt în [schema documentată](data-model.md) și [schema SQL](../schema/data-model.sql).

Conversia în euro acceptă doar cotații BNR din ziua tranzacției sau din cele șapte zile anterioare. Păstrăm data tranzacției, câmpul din care provine și identificatorii cursurilor utilizate. [Regula de conversie](data-model.md#reproducerea-versiunii-private) explică diferența dintre recalcularea cu toate arhivele și reproducerea versiunii private.

Trei exemple reale din [eșantionul relațional](data-sample-normalized.json); ID-urile `sample-...` sunt referințe tehnice provizorii. Autoritățile și sursele referite se găsesc în entitățile separate din același fișier:

```jsonl
{"record_id":"sample-record-0001","authority_id":"sample-org-0001","record_type":"published_contract","procurement_reference":"A/1605/1","title":"CONTRACT FURNIZARE REACTIVI","cpv_code":"24496500-2","cpv_scheme_version":"unknown","amount_source":"1568.50","currency_source":"RON","source_resource_id":"c6abc0ef-3efb-4aef-bc0a-411f8cab2a28"}
{"record_id":"sample-record-0009","authority_id":"sample-org-0009","record_type":"subsequent_contract","procurement_reference":"CS 1-AC 572 EDB","title":"MENTENANTA INSTALATII MT-JT ZONA RESITA EDB","cpv_code":"45315500-3","cpv_scheme_version":"unknown","amount_source":"1727061.4700","currency_source":"RON","source_resource_id":"37a5429a-891f-470c-8e97-87d1d835a5fa"}
{"record_id":"sample-record-0017","authority_id":"sample-org-0017","record_type":"direct_purchase","procurement_reference":"DA25231029","title":"Achizitie aparat aerosoli","cpv_code":"24959100-2","cpv_scheme_version":"unknown","amount_source":"137","currency_source":"RON","source_resource_id":"3e827637-6aba-4b47-85c9-e09f05c71057"}
```

[Eșantionul CSV](data-sample.csv) include câte opt rânduri din patru extrase, contracte din 2007, contracte subsecvente din 2016, achiziții directe din 2020 și contracte publicate din 2025. Exemplul relațional cuprinde 32 de înregistrări, 32 de organizații provizorii, 31 de coduri CPV și patru surse. Exemplul nu completează furnizorii, pozițiile și conversiile.

## 5. Cum demonstrăm utilitatea?

Pentru `dataset-v1` putem reproduce numărul de rânduri eligibile, conversiile în euro și rezultatele verificărilor. [Ghidul de reproducere](../README.md#rebuild-dataset-v1-locally) descrie pașii și comparația cu cele patru tabele ale versiunii private.

[Demonstrația pentru hârtie A4](../rag/APP.md) arată de ce două valori totale nu sunt suficiente pentru o comparație pe unitate. Fișele de demonstrație provin din extinderea din 2026. Ele completează exemplul de utilizare și nu intră în totalurile raportate pentru 2007–2025.

Analizele viitoare pot aborda prețurile unitare sau relațiile dintre autorități și furnizori. Pentru comparațiile de preț trebuie verificate cantitățile, unitățile de măsură și caracteristicile produselor. O valoare neobișnuită justifică o verificare suplimentară și nu dovedește existența unei nereguli.
