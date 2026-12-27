---
name: test-data
description: Synthetic test data method for the Agentic Virtual Team - deterministic generation from JSON Schema or OpenAPI with a fixed seed, realistic values through constraints, edge cases, loading scripts for test databases, and a scan for real personal data.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# test-data

## Quando usare questa skill

Quando sei `TestData` e devi preparare dati per i test, o controllare che dei file non contengano dati personali.

## 1. Generare dallo schema, con un seme fisso

```
python "${CLAUDE_PLUGIN_ROOT}/skills/test-data/scripts/gen-data.py" --root "${CLAUDE_PROJECT_DIR}" --schema tests/data/schemi/ordine.json --seed 42 --rows 200 --edge-cases --out tests/data/ordini.json
```

- Lo schema è un file JSON Schema in JSON o YAML, oppure uno schema di un contratto OpenAPI 3: `--schema "contratti/api.yaml#/components/schemas/Ordine"`.
- Stesso schema, seme, righe, opzioni e `generator_version` danno gli stessi byte, su ogni macchina.
- `--out` accetta solo file `.json` in `tests/data/`. Senza `--out` i dati tornano nel campo `data`: va bene solo per poche righe.
- Un file esistente con altro contenuto non si sostituisce: `OUTPUT_EXISTS`.
- Al massimo 10.000 righe e 5 MiB per file. Oltre, più file con semi diversi.

Scrivi accanto ai dati un file con lo stesso nome, per esempio `tests/data/ordini.seme.yaml`, con i valori restituiti dallo script:

```yaml
schema: tests/data/schemi/ordine.json
seed: 42
rows: 200
edge_cases: true
generator_version: 1.0.0
sha256: <impronta restituita>
```

`SCHEMA_INVALID` indica il punto da correggere: una parola chiave non gestita, vincoli che si escludono, una ricorsione senza fine. Non aggirarlo con dati scritti a mano.

## 2. Valori realistici

I valori vengono solo dai vincoli: lo script non deduce niente dal nome di un campo. Un `prezzo` senza `maximum` può valere qualsiasi numero. Se lo schema è troppo largo, scrivine una versione più stretta in `tests/data/schemi/`; il contratto non si modifica.

| Giusto | Sbagliato |
|---|---|
| `{type: number, minimum: 0, maximum: 500, multipleOf: 0.01}` | `{type: number}` per un prezzo |
| `{enum: [pagato, pagato, pagato, annullato]}`: tre su quattro | `{type: string}` per uno stato |
| `{type: string, format: email}`: sempre `example.com` | un `pattern` con il dominio di un'azienda vera |
| `{type: string, pattern: "^ORD-[0-9]{4}$"}` | `{type: string}` per un codice |

- Con `pattern` lo script prova prima un'email e un indirizzo su `example.com`, poi un testo che rispetta l'espressione. Se l'espressione ammette solo altri domini può dare `PII_FOUND` o un dominio vero in un URL: metti `example.com` nel `pattern`.
- `minLength` allunga `email` (fino a 76 caratteri), `uri` e `byte`; con gli altri formati un minimo più lungo del valore dà `SCHEMA_INVALID`.
- I campi facoltativi annidati compaiono meno spesso, per tenere piccoli gli schemi ricorsivi: se un test ne ha bisogno, mettili in `required`.
- Formati riempiti: `date`, `date-time`, `email`, `uri`, `uuid`, `ipv4`, `ipv6`, `byte`, `int32`, `int64`. Un altro formato dà la nota `SCHEMA_KEYWORD_UNSUPPORTED` e un testo qualsiasi.
- Nomi, indirizzi e città: usa un `enum` di valori inventati.
- Le righe sono indipendenti. Per i riferimenti tra tabelle usa lo stesso `enum` di ID nei due schemi. Una data di fine dopo quella di inizio non si può esprimere: scegli intervalli che non si sovrappongono.

## 3. Casi limite

`--edge-cases` aggiunge 8 righe in fondo, dopo le `--rows` normali. Provano, dove lo schema li ammette:

- testo vuoto, lunghezza minima e massima, spazi ai lati, a capo e tabulazione, virgolette e segni speciali, lettere accentate, ideogrammi, emoji;
- date ai confini: 29 febbraio, 1970, anno 1 e 9999, ore del cambio dell'ora legale;
- minimo, massimo, zero, uno sopra e uno sotto lo zero;
- elenchi vuoti e pieni, campi facoltativi tutti assenti.

Sono al massimo 8 righe: un campo con molti casi, o un `enum` lungo, non li prova tutti. `EDGE_CASE_SKIPPED` dice quali limiti sono troppo grandi per essere provati. Gli importi negativi escono solo se `minimum` li ammette. Per i dati che devono essere rifiutati scrivi uno schema a parte che li descrive, in un file con un nome chiaro (`ordini-non-validi.json`).

## 4. Caricare nei database di test

- Scrivi lo script di caricamento in `tests/data/`, nel linguaggio del progetto: legge il JSON e inserisce con **query parametrizzate**. I casi limite contengono virgolette e punti e virgola.
- L'indirizzo del database arriva dall'ambiente, mai scritto nello script. Lo script si ferma se la variabile manca.
- Carica in una transazione e in ordine di dipendenza: prima le tabelle a cui le altre si riferiscono.
- Tu non lo esegui: lo fa chi prepara l'ambiente di test. Mai sulla produzione.

## 5. Verificare che non ci siano dati reali

Prima di ogni consegna, su tutta la cartella:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/test-data/scripts/pii-scan.py" --root "${CLAUDE_PROJECT_DIR}" --path tests/data
```

- `PII_FOUND` blocca la consegna. L'uscita dice tipo, file e riga, mai il valore: non riportarlo nemmeno tu.
- `FILE_SKIPPED` o `WALK_TRUNCATED` danno `not_run`: quei file (binari, troppo grandi, illeggibili) non sono stati controllati.
- Riconosce email, IBAN, codici fiscali, numeri di carta dei circuiti principali, cellulari italiani e telefoni con `+39` o `0039`.
- **Non** riconosce nomi, indirizzi, date di nascita, documenti, telefoni esteri, fissi senza prefisso internazionale, `39` senza `+`, numeri attaccati ad altre lettere o cifre (`tel_333...`), codici fiscali con omocodia o spezzati, vecchie carte Visa a 13 cifre. Un `pass` non prova che i dati siano inventati. Lo prova il fatto che vengono da `gen-data.py`.
- Falsi allarmi possibili: un codice di 10 cifre che comincia per 32-39 sembra un cellulare, uno di 16-19 cifre può sembrare una carta. Negli schemi usa codici con un prefisso di lettere attaccato.
- I domini riservati agli esempi (`example.com`, `.test`, `.invalid`) sono ammessi.
- `gen-data.py` fa lo stesso controllo e non scrive un file che non lo passa. Per un campo telefono non usare un `pattern` di cellulare italiano, che dà sempre `PII_FOUND`: usa un `enum` con segnaposto come `TEL-0001`.

Mai copiare dati reali, nemmeno anonimizzati a mano: chi conosce il contesto può risalire alla persona.

## Script

| Comando | Cosa fa | Codici |
|---|---|---|
| `gen-data.py --schema S --seed N --rows R [--edge-cases] [--out F]` | genera i dati dallo schema | `SCHEMA_INVALID`, `PII_FOUND`, `OUTPUT_EXISTS`, `INPUT_TOO_LARGE`, `INPUT_NOT_FOUND` (`fail`); `CONTRACT_FORMAT_UNSUPPORTED` (`not_run`); `ARGS_INVALID` (`error`); note `EDGE_CASE_SKIPPED`, `SCHEMA_KEYWORD_UNSUPPORTED` |
| `pii-scan.py --path P [P...]` | cerca dati personali nei file | `PII_FOUND` (`fail`); `FILE_SKIPPED`, `WALK_TRUNCATED`, `NO_FILES` (`not_run`) |

Un `not_run` o un `error` non è un successo: dichiaralo nel report.
