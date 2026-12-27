---
name: domain-modeling
description: How the Agentic Virtual Team models a project domain from requirements and glossary - entities, value objects, aggregates, invariants, bounded contexts only when warranted - in a fixed Markdown format with a Mermaid ER diagram and a SQL schema that is actually compiled.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# domain-modeling

## Quando usare questa skill

In fase `architettura` e nelle `feature` che introducono entità nuove. La precarica `DomainModeling`. Il modello è piccolo quanto il dominio: ogni entità, confine e regola nasce da un requisito.

## 1. Termini

- Parti dal `Glossario` del documento dei requisiti. Un nome del modello è un termine del glossario, scritto uguale, maiuscole comprese.
- Due parole per la stessa cosa, o una parola per due cose, sono una domanda per l'utente, non una scelta tua.
- Manca un termine? Non modifichi il glossario: lo proponi nel report con la definizione e la fonte. Finché non entra, `domain-check.py` resta `fail` ed è giusto così.

## 2. Entità o oggetto valore

| Domanda | Entità | Oggetto valore |
|---|---|---|
| Se cambiano tutti gli attributi, è ancora la stessa cosa? | sì | no |
| Due con gli stessi dati sono intercambiabili? | no | sì |
| Ha una storia o uno stato che cambia? | sì | si sostituisce intero |

Nel dubbio è un oggetto valore: costa meno. Importo, intervallo di date, indirizzo di spedizione *di un ordine* sono valori; l'indirizzo salvato nella rubrica del cliente, che si modifica e si riusa, è un'entità.

Non segnalare come mancanti le entità senza requisito ("servirà il catalogo"): si annotano sotto `Note`.

## 3. Aggregati

Un aggregato è ciò che deve essere coerente **alla fine di ogni transazione**. Il confine lo decidono le invarianti, non le relazioni.

- Un'invariante che coinvolge due entità le mette nello stesso aggregato. Se tra le due basta la coerenza dopo qualche secondo, stanno in aggregati diversi.
- Da fuori si cita solo la radice, con il suo identificativo.
- Segnale di aggregato troppo grande: due utenti che lavorano su parti diverse si bloccano a vicenda, o si caricano centinaia di righe per cambiarne una.
- Segnale di aggregato troppo piccolo: per rispettare una regola il codice deve aprire una transazione su due aggregati.

Sbagliato: `Cliente` contiene i suoi `Ordini` perché "il cliente ha ordini". Giusto: due aggregati; l'ordine cita `cliente_id`.

## 4. Invarianti

- Una frase verificabile, sempre vera: "il totale è la somma delle righe". Non "i dati sono corretti".
- Ognuna cita almeno un requisito e dice **dove si garantisce**: vincolo dello schema se il database può esprimerlo, altrimenti la radice dell'aggregato. Un controllo solo nell'interfaccia non garantisce niente.
- Una regola senza requisito è un requisito mancante: la proponi, non la inventi.

## 5. Contesti delimitati

Di norma **uno solo**, e la sezione `Contesti delimitati` non c'è. Si divide solo se un requisito mostra che lo stesso termine ha regole diverse per gruppi diversi, o che due parti cambiano e si rilasciano per conto loro. Dimensione del codice, ordine o "un domani" non sono motivi. La colonna `Motivo` cita il requisito, e lo script verifica che esista.

## 6. Formato di `modello.md`

File: `.team-memory/progetto/dominio/modello.md`. Sezioni di livello 2, nomi e colonne esatti; esempio completo in `references/esempio-modello.md`.

| Sezione | Contenuto |
|---|---|
| `Entità` | Entità \| Termine \| Aggregato \| Descrizione |
| `Oggetti valore` (facoltativa) | Oggetto valore \| Termine \| Usato da \| Descrizione |
| `Aggregati` | Aggregato \| Radice \| Perché è un confine |
| `Contesti delimitati` (facoltativa) | Contesto \| Aggregati \| Motivo |
| `Invarianti` | ID \| Invariante \| Aggregato \| Requisiti \| Dove si garantisce |
| `Diagramma ER` | un blocco `mermaid` che comincia con `erDiagram` |
| `Note` (facoltativa) | testo libero |

- Il carattere `|` si usa solo nelle tabelle: una riga che lo contiene nell'introduzione (`Versione 1 | bozza`) è `PARSE_ERROR`.
- Una tabella per sezione, senza righe vuote in mezzo. Più valori in una cella: separati da virgola. Gli ID `INV-01` valgono solo in questo documento.
- Nel diagramma ogni entità della tabella ha il suo blocco, con almeno un attributo `PK`; nomi con lettere ASCII, cifre e `_`, uguali a quelli della tabella.
- Attributo: `tipo nome [PK|FK|UK] ["nota"]`. Relazione: `CLIENTE ||--o{ ORDINE : "effettua"`, con la cardinalità ai due estremi (`||` uno, `o|` zero o uno, `|{` uno o più, `o{` zero o più) e l'etichetta.
- Il tipo nel diagramma non può contenere una virgola (limite di Mermaid): scrivi `numeric totale "precisione 12,2"`, non `numeric(12,2) totale`. La precisione vera sta nello schema SQL.
- Una relazione molti a molti con dati propri (data, ruolo) è un'entità, non una linea.

## 7. Schema SQL

File: `.team-memory/progetto/contratti/schema-vN.sql`, dal modello; esempio in `references/esempio-schema.sql`. Dopo l'approvazione una versione non si modifica: se ne scrive una nuova. Le migrazioni le scrive `DataEngineer`.

| Dato | Tipo | Perché |
|---|---|---|
| Importo | intero in centesimi più valuta, o `numeric(p,s)` | mai virgola mobile |
| Istante | `timestamptz`, in UTC | senza fuso l'ora è ambigua |
| Data di calendario (nascita, scadenza) | `date` | un istante cambierebbe giorno con il fuso |
| Identificativo esposto all'esterno | `uuid` | un numero progressivo rivela volumi e si indovina |
| Codice con zeri iniziali (CAP, codice fiscale) | testo | non è un numero |
| Stato | testo con `CHECK`, o tabella se l'elenco cambia | valori ammessi visibili nello schema |

- `NOT NULL` è la regola; un campo facoltativo ha un requisito che lo dice.
- Ogni invariante garantita dallo schema ha il suo vincolo, con l'ID in un commento.
- Ogni chiave esterna dichiara che cosa succede alla cancellazione e ha un indice se si cerca da quel lato.
- Le scelte diverse da quelle del progetto (convenzioni già in uso, ADR) si allineano al progetto, non a questa tabella.

## Script

```
python "${CLAUDE_PLUGIN_ROOT}/skills/domain-modeling/scripts/domain-check.py" --root "${CLAUDE_PROJECT_DIR}" --model .team-memory/progetto/dominio/modello.md --glossary .team-memory/progetto/requisiti/requisiti.md
```

```
python "${CLAUDE_PLUGIN_ROOT}/skills/domain-modeling/scripts/ddl-compile.py" --root "${CLAUDE_PROJECT_DIR}" .team-memory/progetto/contratti/schema-v1.sql --engine sqlite
```

| Comando | Cosa fa | Codici |
|---|---|---|
| `domain-check.py --model M --glossary G` | formato, chiavi, relazioni, termini, aggregati, invarianti | `ENTITY_WITHOUT_KEY`, `RELATION_UNDEFINED_TARGET`, `CARDINALITY_MISSING`, `TERM_NOT_IN_GLOSSARY`, `INVARIANT_WITHOUT_REQUIREMENT`, `ELEMENT_UNDEFINED`, `ELEMENT_DUPLICATE`, `PARSE_ERROR`, `UNDEFINED_ID` (requisito di un'invariante o di un contesto; avviso se `G` non contiene requisiti), `MODEL_NOT_FOUND`, `REQUIREMENTS_NOT_FOUND`, `INPUT_INVALID` (glossario vuoto) |
| `ddl-compile.py S [--engine sqlite\|postgres]` | crea davvero lo schema in un database usa e getta | `DDL_ERROR` (con riga), `TYPES_NOT_VERIFIED` (nota), `SQL_UNCHECKED`, `CLEANUP_INCOMPLETE` (avvisi); `ENGINE_NOT_AVAILABLE`, `NO_SQL_STATEMENTS`, `INPUT_TOO_LARGE` (`not_run`); `TOOL_TIMEOUT`, `TOOL_ERROR` (`error`) |

**`domain-check.py`** controlla che il modello sia completo e coerente, non che sia quello giusto. Se differisce solo per le maiuscole, il messaggio dice il nome esatto.

**`ddl-compile.py`**
- `sqlite` (predefinito) lavora in memoria. Accetta qualunque nome di tipo: un `pass` prova sintassi, chiavi esterne, viste e indici, **non** i tipi. Scrivilo nel report. Non controlla il corpo dei trigger.
- Con Python precedente alla 3.12 un nome sbagliato tra virgolette doppie passa come stringa: l'avviso `SQL_UNCHECKED` lo dice, riportalo.
- Uno schema che usa sintassi di PostgreSQL (`GENERATED ... AS IDENTITY`, `DEFAULT now()`, `CREATE TYPE`, `jsonb_path_ops`) fallisce con `sqlite` pur essendo valido: non riscriverlo per farlo passare, usa `--engine postgres`.
- `postgres` usa un contenitore senza rete che si elimina alla fine. Servono Docker attivo e un'immagine `postgres` già scaricata: lo script non la scarica. Altrimenti `ENGINE_NOT_AVAILABLE`: chiedi all'utente se vuole prepararla, tramite il manager, e dichiara il controllo non eseguito. Una stringa va separata con uno spazio da ciò che la precede (`date '2026-01-01'`). Oltre 2000 istruzioni o 500 kB il controllo è `not_run`: dividi lo schema. Con `CLEANUP_INCOMPLETE` dì all'utente quale contenitore cercare.
- Uno schema contiene **solo definizioni**: `CREATE TABLE`, `INDEX`, `VIEW`, `TRIGGER`, `ALTER TABLE`, `DROP`, `BEGIN` con il suo `COMMIT`; con `postgres` anche `COMMENT ON` e `CREATE` di `TYPE`, `DOMAIN`, `SEQUENCE`, `SCHEMA`, `FUNCTION` (corpo tra `$$`), `MATERIALIZED VIEW`, `POLICY`, più `ALTER TYPE ... ADD VALUE` e `ALTER SEQUENCE ... OWNED BY`. Tutto il resto è `DDL_ERROR` e niente viene eseguito: `SELECT`, `INSERT`, `CREATE TABLE ... AS`, tabelle temporanee, `PRAGMA`, estensioni, comandi di `psql`. I dati iniziali stanno in una migrazione.

Se uno script manca o dà `not_run`, dichiaralo nel report: il controllo non è eseguito e non è un successo.

## Riferimenti

- `references/esempio-modello.md`: modello completo, valido per `domain-check.py`.
- `references/esempio-schema.sql`: lo schema che ne deriva.
