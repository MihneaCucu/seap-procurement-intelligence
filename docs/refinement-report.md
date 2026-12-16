# Achiziții publice SEAP · Verificarea și filtrarea datelor

**Toate resursele din manifest** · Resurse 86/86 · 2007–2025 · Rânduri importate **20.412.240**

Verificările de text și CPV se aplică tuturor rândurilor importate. Filtrarea pentru analiza valorilor păstrează **19.848.616** dintre acestea. Rapoartele includ doar totaluri. Tabelele de lucru rămân private.

## Date personale

Verificăm titlurile, referințele achizițiilor și ale anunțurilor, etichetele CPV originale, denumirile autorităților, loturile și tipurile de contracte și proceduri.

| Rezultat | Rânduri semnalate |
| --- | ---: |
| Adresă de e-mail | 89 |
| Număr cu format de telefon românesc | 8.177 |
| Posibil identificator personal de 13 cifre | 2.284 |
| Posibil IBAN românesc | 28 |
| Indiciu de adresă sau contact personal | 49.390 |
| Cel puțin un semnal | 59.835 |

Categoriile se pot suprapune. Un semnal poate fi un cod de produs sau un contact instituțional. Regulile pot omite nume de persoane și nu garantează anonimizarea.

| Câmpuri ascunse | Rânduri |
| --- | ---: |
| Textul achiziției în `procurement_analysis_refined` | 58.508 |
| Identitatea furnizorului în `supplier_analysis_screened` | 3.149.314 |

Ascundem câmpurile text în rândurile eligibile marcate. Afișăm furnizorul doar dacă identificatorul și numele corespund unei persoane juridice și verificările suplimentare nu indică date de contact sau o formă de persoană fizică.

## Organizații și furnizori

Am comparat identificatorii și denumirile normalizate cu [registrul ONRC din 19.10.2026](https://data.gov.ro/dataset/firme-19-10-2026). Pentru potrivirile acceptate cerem un identificator unic în registru și o similaritate Jaro–Winkler de cel puțin 0,90 pentru România sau 0,98 când țara lipsește.

| Rezultat | Organizații provizorii |
| --- | ---: |
| Potrivire susținută cu o persoană juridică | 223.287 |
| Potrivire cu o formă PFA, II, IF, PF sau AF | 12.716 |
| Identificator găsit, denumire de verificat | 25.173 |
| Mai multe înregistrări ONRC pentru identificator | 13.907 |
| Identificator absent din registrul consultat | 36.242 |
| Identificator lipsă | 88.749 |
| Entitate străină în afara verificării | 1.175 |
| Identificator găsit, formă juridică de verificat | 119 |

Înainte de verificare, numărul identificatorilor provizorii este 401.368. După gruparea potrivirilor susținute de registru, numărul identităților este **304.413**. Registrul consultat nu certifică forma juridică ori activitatea unei firme la data unui contract istoric. Absența unei instituții publice din registru poate fi firească.

## Coduri CPV

Folosim [nomenclatorul CPV 2008 și corespondența istorică TED](https://ted.europa.eu/ro/simap/cpv). Alegem versiunea după data publicării sau, în lipsa acesteia, după data tranzacției. Dacă versiunea rămâne incertă, nu atribuim automat o etichetă actuală.

| Rezultat | Rânduri |
| --- | ---: |
| Cod prezent în versiunea 2008 | 11.812.409 |
| Cod prezent în ambele versiuni | 8.248.705 |
| Cod din versiunea 2003 | 51.963 |
| Cod vechi folosit după schimbarea versiunii | 9.321 |
| Cod din 2008 folosit înainte de intrarea în vigoare | 341 |
| Cod derivat dintr-o denumire unică Rev.2 | 57.971 |
| Cod lipsă, nerecuperat | 231.530 |
| Cod absent din nomenclatoare | 0 |
| Cifră de control sau versiune de verificat | 0 |

Pentru a deriva un cod lipsă cerem o denumire normalizată cu o singură potrivire, marcajul Rev.2 și o dată compatibilă. Păstrăm codul original în baza locală și marcăm originea celui derivat în `cpv_code_origin`.

Vederea `procurement_records_ml_v2` păstrează rânduri eligibile cu versiune CPV identificată și fără semnale în câmpurile scanate. Numărul lor este **19.586.239**.

## Perechi candidate la verificarea duplicatelor

Perechi candidate **1.655.677** · Înregistrări distincte implicate **1.586.967**

O înregistrare poate apărea în mai multe perechi. Nu eliminăm automat perechile candidate.

| Rezultat | Perechi candidate |
| --- | ---: |
| Prioritate ridicată | 291.302 |
| Aceeași referință și același câmp de anunț | 1.250.063 |
| Descrieri similare | 114.312 |

Grupăm după autoritate, furnizor, tip de înregistrare, zi, monedă, valoare rotunjită la două zecimale, CPV și lot. În fiecare grup comparăm referințele, anunțurile și descrierile. Pentru similaritatea descrierilor cerem minimum 12 caractere și comparăm cel mult primele 1.000, cu un prag de 0,98.

Grupuri cu peste 20 de rânduri excluse din comparațiile două câte două · **88**. Metoda poate omite dubluri din grupuri diferite sau mari.

Pentru verificarea manuală selectăm determinist cel mult zece perechi pe nivel. Numărul perechilor comparate automat în surse este **30**. Eșantionul nu estimează frecvența duplicatelor reale.

| Rezultat | Perechi comparate |
| --- | ---: |
| Prioritate ridicată | 10 |
| Aceeași referință și același câmp de anunț | 10 |
| Descrieri similare | 10 |
