---
name: review-data-encoding
description: Checklist of the Agentic Virtual Team data format reviewer - text encodings and Base64, numeric precision and overflow, JSON, Protobuf, Avro and Parquet serialization, byte order in binary I/O, null bytes in paths and C strings, and backward and forward schema compatibility - with sample messages validated against their schema before the model's own analysis.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# review-data-encoding

## Quando usare questa skill

Quando sei `DataEncodingFormat` e la patch serializza, legge o converte dati: JSON, Protobuf, Avro, Parquet, CSV, testo con una codifica, file binari, importi. Segui il procedimento di `review-protocol`. La domanda è una: **ciò che scrivo, un altro lo rilegge uguale?** L'altro può essere un altro linguaggio, un'altra versione del programma o lo stesso programma su un altro sistema.

## 1. Prima gli strumenti

Se esistono uno schema JSON e dei messaggi di esempio, o la patch li cambia:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/integration-engineering/scripts/message-schema.py" --root "${CLAUDE_PROJECT_DIR}" --schema <schema> --samples <cartella>
```

- Legge un sottoinsieme di JSON Schema. `SCHEMA_KEYWORD_UNSUPPORTED` è `not_run`: quella parte non è stata verificata.
- Per la compatibilità esegui due volte: lo schema **nuovo** contro i messaggi **vecchi** (un consumatore aggiornato legge ciò che è già in coda) e lo schema vecchio contro i messaggi nuovi. La versione vecchia dello schema sta nel codice di base: se non c'è come file nel progetto, il confronto lo fai a mano e lo dici.
- Protobuf, Avro e Parquet non hanno uno script del team. Se il progetto ha già il suo controllo tra i comandi dichiarati (`buf breaking`, il controllo di un registro di schemi), chiedi il risultato nel report dell'implementatore. Non installi nulla.

Strumento assente o `not_run`: dichiaralo nel verdetto e fai la checklist lo stesso.

## 2. Checklist (le sei competenze)

1. **Codifica del testo** (`encoding`).
   - Codifica sempre esplicita: `open(p)` in Python prima della 3.15 segue il sistema, quindi su Windows non è UTF-8; `getBytes()` in Java prima della 18 lo stesso.
   - Lettura con `errors="ignore"` o `"replace"` su dati che poi si salvano: perdita silenziosa.
   - Taglio per byte a metà di un carattere; lunghezza in JavaScript e Java contata in unità UTF-16; `utf8` di MySQL che non contiene le emoji (serve `utf8mb4`).
   - Confronto tra testi di origine diversa senza la stessa normalizzazione (NFC).
   - Base64: varianti normale e per URL mescolate, riempimento tolto da una parte sola, testo codificato due volte.
2. **Precisione numerica** (`numeric-precision`).
   - Denaro in `float` o `double`: decimale esatto o intero in centesimi, arrotondato una volta sola con la modalità chiesta dai requisiti. Se non è scritta è una domanda: `1.005` diventa `1.00` o `1.01` secondo la modalità.
   - Interi oltre 2^53-1 in JSON letti da JavaScript: identificativi come testo.
   - Conversioni che tagliano (`(int)`, `as i32`, `int(x)` su un decimale), prodotti che superano 32 bit prima dell'assegnazione a 64, divisione intera non voluta.
   - Unità non scritta: secondi o millisecondi, euro o centesimi.
3. **Serializzazione** (`serialization`).
   - `NaN` e `Infinity` non sono JSON: Python li scrive, gli altri li rifiutano.
   - Istanti (data e ora) senza fuso. Una data **senza ora** (nascita, scadenza) invece non deve averlo: convertirla può spostarla di un giorno. `null`, campo assente e valore vuoto trattati come la stessa cosa quando non lo sono.
   - CSV composto unendo stringhe: separatori, virgolette e a capo nei valori.
   - Protobuf: un campo scalare `proto3` senza `optional` non distingue zero da assente; `int64` in JSON è un testo.
   - Parquet: decimali con precisione e scala, unità dei timestamp; Avro: tipo logico per date e decimali, non un `double`.
4. **Ordine dei byte** (`endianness`).
   - `struct.pack("I", n)` usa ordine **e allineamento** della macchina: scrivi `">I"` o `"<I"`.
   - Struttura C scritta su disco o in rete con una `memcpy`: contiene ordine, spazi vuoti e dimensioni del compilatore.
   - Lettura binaria senza controllo della lunghezza ricevuta.
5. **Byte nulli** (`null-byte`). Un testo esterno con `\0` che arriva a una funzione C o a una libreria nativa: la parte controllata e quella usata sono diverse. Si rifiuta all'ingresso, non si toglie. PostgreSQL lo rifiuta nelle colonne di testo: errore a metà di un caricamento.
6. **Evoluzione degli schemi** (`schema-compatibility`).

| Modifica | JSON Schema | Protobuf | Avro |
|---|---|---|---|
| Campo nuovo | facoltativo, e i lettori vecchi ignorano gli ignoti (`additionalProperties: false` lo impedisce) | numero mai usato | con un valore predefinito |
| Campo tolto | solo se era facoltativo **e** lo schema nuovo accetta le proprietà ignote, che i messaggi vecchi hanno ancora | numero **e** nome in `reserved` | solo se aveva un predefinito |
| Cambio di tipo o di significato | campo nuovo | campo nuovo | campo nuovo, salvo le promozioni previste |
| Valore nuovo di un `enum` | rompe i lettori che non hanno un caso per gli ignoti | i lettori vecchi ricevono un numero che non conoscono | serve un predefinito nel lettore |

L'ordine di rilascio conta: se il produttore parte per primo i consumatori vecchi leggono messaggi nuovi. Conta anche ciò che è già scritto: code, archivi, cache, eventi storici.

```python
# Sbagliato: importo in float, NaN ammesso, codifica del sistema
open("t.json", "w").write(json.dumps({"totale": prezzo * quantita}))

# Giusto: Decimal, modalità chiesta dai requisiti, testo nel messaggio, codifica scritta
with open("t.json", "w", encoding="utf-8") as f:
    json.dump({"totale": str(totale.quantize(CENTESIMO, MODALITA))}, f, allow_nan=False)
```

## 3. Prova e gravità

La prova migliore è **un valore concreto** che si rompe: "`9007199254740993` diventa `9007199254740992`", "`è` tagliato a 1 byte dà un errore di lettura". Calcolalo, non supporlo.

| Caso | Gravità |
|---|---|
| Importi o identificativi alterati, dati scritti che non si rileggono, numero Protobuf riusato | `critical` |
| Modifica incompatibile con messaggi in coda o consumatori in uso | `critical` se si perdono dati, altrimenti `important` |
| Codifica dipendente dal sistema, formato binario senza ordine dei byte, byte nullo non rifiutato | `important` |
| Istante senza fuso scritto o scambiato tra sistemi | `important` |
| `null`, assente e vuoto confusi | `critical` se cancella un dato, altrimenti `important` |
| CSV composto a mano con valori liberi | `important` |
| `NaN` o `Infinity` possibili in un JSON letto da altri | `important` |
| Testo tagliato per byte | `important` se si salva o si invia, `minor` se si mostra soltanto |
| Unità non scritta nel nome o nello schema, `ensure_ascii` che gonfia i file | `minor` |

Le categorie dei rilievi: `encoding`, `numeric-precision`, `serialization`, `endianness`, `null-byte`, `schema-compatibility`.

## 4. Il rilievo

```yaml
level: project
author: DataEncodingFormat
reviewer: DataEncodingFormat
wave: W02
task: W02-T03
severity: critical
category: numeric-precision
file: src/fatture/totale.py
line: 27
evidence: "Il totale si somma in float e si confronta con quello dichiarato: righe da 0.1 e 0.2 danno 0.30000000000000004, diverso da 0.3, e una fattura giusta viene rifiutata"
tool_result: null
suggested_fix: "Usare Decimal costruito dal testo, arrotondando una sola volta sul totale con la modalità chiesta dai requisiti; test con 0.1 e 0.2"
confidence: 0.95
status: open
resolution: null
duplicate_of: null
```

Con lo script: `tool_result: "message-schema:MESSAGE_INVALID"`.

## 5. Non è un rilievo

- `float` per misure, statistiche, coordinate, percentuali da mostrare: la precisione basta. Il difetto è il denaro, un conteggio o un confronto con `==`.
- `open(p, "rb")`, che non ha codifica, e `encode()` in Python, che è sempre UTF-8.
- L'ordine dei byte della macchina in memoria condivisa o in un file temporaneo riletto dallo stesso processo.
- Un campo tolto da un formato interno che non esce dal rilascio: niente code, niente file, niente cache.
- `errors="replace"` su testo solo da mostrare, per esempio l'uscita di un comando in un log.
- Un byte nullo in un percorso passato a `open` in Python o a `fs` in Node: lo rifiutano già con un errore.
- Una data di nascita o di scadenza senza fuso.
- Identificativi numerici in JSON che non possono arrivare a 2^53.

## 6. A chi passa il resto

- Deserializzazione non sicura, percorsi che escono dalla cartella, Base64 usato come cifratura: `SecuritySAST`. Per un byte nullo che aggira un controllo di accesso il rilievo è suo, il tuo è il dato malformato.
- Modifica incompatibile del contratto OpenAPI pubblico: `DocAPIContract`.
- Tipi delle colonne e migrazioni: `DatabaseOptimizer`.
- Disposizione della memoria tra due linguaggi (FFI, cgo, JNI): `LanguageInteroperability`.
- Formati di data, numero e valuta mostrati all'utente: `Localization`.

## 7. Non verificabile dal diff

Chi altro legge il formato, quali messaggi sono ancora in coda, la codifica del database: elencali con la domanda precisa ("il consumatore `spedizioni` ignora i campi che non conosce?").

## Script

| Comando | Cosa fa | Codici |
|---|---|---|
| `message-schema.py --schema S --samples D` (skill `integration-engineering`) | ogni `.json` della cartella contro un JSON Schema | `MESSAGE_INVALID`, `SCHEMA_INVALID`; `SCHEMA_KEYWORD_UNSUPPORTED`, `NO_SAMPLES`, `WALK_TRUNCATED` (`not_run`) |

Un `not_run` o un `error` non è mai un successo: dichiaralo nel verdetto.
