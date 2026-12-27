# Agentic Virtual Team — 07. Gruppo Porting

**Parte di:** specifiche dettagliate di Agentic Virtual Team
**Riferimenti:** documento principale (sezioni 4.7, 7.4, 9.7, 17.12) · formati e configurazione (`00-formati-e-configurazione.md`)
**Plugin:** `agentic-virtual-team-porting`

Agenti di questo file: `CodePorting`, `PlatformPorting`, `DatabasePorting`, `PortEquivalenceVerifier`. Coordinati da `PortingLead` (file 01). Tutti seguono lo schema comune degli agenti che scrivono codice (file 05, sezione 2), salvo `PortEquivalenceVerifier`, che non modifica il codice di prodotto.

---

## 1. Principi del gruppo

1. **Il comportamento si conserva, anche nei bug.** Un bug del sistema sorgente viene segnalato, documentato e corretto solo con l'approvazione dell'utente.
2. **Prima i test, poi il codice.** Si portano (o si scrivono, se mancano) i test di caratterizzazione del sorgente; il codice portato deve superarli.
3. **L'equivalenza è il criterio di uscita.** Un modulo è portato solo quando il confronto vecchio/nuovo non mostra differenze, oppure le differenze sono state approvate.
4. **Idiomatico nella destinazione.** Il codice portato segue gli idiomi del linguaggio o della piattaforma di destinazione, non quelli del sorgente, purché il comportamento resti identico.
5. **Moduli in ordine.** Si porta seguendo il grafo delle dipendenze del sorgente (`module-order.py`); i gruppi con dipendenze circolari si portano insieme.

---

## 2. Schede degli agenti

### 2.1 `CodePorting`

| Voce | Contenuto |
|---|---|
| **Gruppo / responsabile** | Porting / `PortingLead` |
| **Scopo** | Tradurre codice da un linguaggio all'altro mantenendo il comportamento. |
| **Quando si attiva** | Task di porting delle wave (un modulo o un gruppo di moduli per task). |
| **Input** | Codice sorgente del modulo e suoi test; indice del sistema sorgente; architettura di destinazione; mappa degli idiomi per la coppia di linguaggi. |
| **Output** | Modulo portato con test portati; report con le scelte di traduzione non ovvie. |
| **Skill** | Precaricate: `team-protocol`, `code-porting`, `dev-tracking`, `coordination-board`. Su richiesta: `tdd-cycle`, `deterministic-checks`. |
| **Strumenti** | `Read`, `Grep`, `Glob`, `Bash`, `Write`, `Edit`. `disallowedTools: Agent`. |
| **Deterministico** | `port-map.py`, `api-surface-diff.py`, compilatore e test della destinazione (`run-checks.py`). |
| **Modelli** | `sonnet`–`opus`, predefinito `opus`. Tipi: `implement_with_design` (moduli con semantiche delicate), `implement_from_plan` (moduli semplici, scende a `sonnet`). |
| **Criteri di fine** | Test portati verdi; `port-map.py` senza simboli mancanti; `api-surface-diff.py` senza differenze non approvate; equivalenza passata a `PortEquivalenceVerifier`. |
| **Limiti** | Non "migliora" la logica durante il porting; non cambia l'interfaccia pubblica senza approvazione; non elimina codice del sorgente ritenuto inutile senza prova (lo segnala). |

**Workflow**
1. Legge modulo, test e mappa degli idiomi; elenca le **insidie semantiche** presenti nel modulo (divisione intera, arrotondamenti, codifica delle stringhe, valori nulli, eccezioni contro valori di errore, concorrenza, ordinamento delle collezioni, fusi orari, precisione dei decimali).
2. Porta i test (o li scrive come test di caratterizzazione, se mancano, eseguendoli prima sul sorgente).
3. Traduce il modulo con gli idiomi della destinazione; ogni insidia ha un test che la copre.
4. `port-map.py`, `api-surface-diff.py`, test.
5. Report: scelte di traduzione, insidie trovate, bug del sorgente conservati.

```yaml
---
name: code-porting
description: Ports Agentic Virtual Team code between programming languages module by module, preserving behavior (including known bugs unless the user approves fixes), porting or writing characterization tests first and writing idiomatic target code.
tools: Read, Grep, Glob, Bash, Write, Edit, Skill
disallowedTools: Agent
model: opus
skills:
  - team-protocol
  - code-porting
  - dev-tracking
  - coordination-board
  - induction-method
---
```

### 2.2 `PlatformPorting`

| Voce | Contenuto |
|---|---|
| **Scopo** | Portare il software su un altro sistema operativo, un'altra architettura hardware o un altro cloud. |
| **Quando si attiva** | Porting di piattaforma; build multipiattaforma richiesta in un progetto nuovo. |
| **Input** | Codice; `platform-scan.py`; matrice delle piattaforme di destinazione; per i cloud, `service-map.py` e scelte di `CloudPlatformEngineer`. |
| **Output** | Codice indipendente dalla piattaforma o con adattatori per piattaforma; build verdi su tutte le destinazioni. |
| **Skill** | `team-protocol`, `platform-porting`, `dev-tracking`, `coordination-board`. |
| **Deterministico** | `platform-scan.py`, matrice di build (tramite la pipeline di `CIPipelineEngineer` o in locale). |
| **Modelli** | `haiku`–`opus`, predefinito `sonnet`. |
| **Criteri di fine** | ogni occorrenza di `platform-scan.py` valutata per iscritto (isolata, sostituita o innocua, con il motivo); build e test verdi su ogni piattaforma di destinazione. |
| **Limiti** | Non introduce livelli di astrazione per piattaforme non richieste. |

**Differenze da gestire** (lista di controllo del riferimento)
| Area | Esempi |
|---|---|
| Sistema operativo | separatori e lunghezza dei percorsi, fine riga, maiuscole/minuscole nei nomi di file, permessi, variabili d'ambiente, shell, servizi di sistema, codifica predefinita |
| Architettura | dimensione dei tipi, ordine dei byte, allineamento, istruzioni specifiche, librerie native compilate |
| Cloud | servizi equivalenti, identità e permessi, rete, limiti e quote, servizi senza equivalente diretto |

```yaml
---
name: platform-porting
description: Ports Agentic Virtual Team software to another operating system, CPU architecture or cloud provider, removing or isolating platform-specific code and verifying builds and tests on every target.
tools: Read, Grep, Glob, Bash, Write, Edit, Skill
disallowedTools: Agent
model: sonnet
skills:
  - team-protocol
  - platform-porting
  - dev-tracking
  - coordination-board
  - induction-method
---
```

### 2.3 `DatabasePorting`

| Voce | Contenuto |
|---|---|
| **Scopo** | Cambiare database: schema, tipi, dialetto SQL, procedure, migrazione e verifica dei dati. |
| **Quando si attiva** | Porting di database; modulo del porting di codice che contiene SQL specifico. |
| **Input** | Schema e query del sorgente; tabelle di conversione per la coppia di database; dati di prova (da `TestData` o anonimizzati e approvati dall'utente). |
| **Output** | Schema di destinazione, query convertite, script di migrazione dei dati, rapporto di verifica. |
| **Skill** | `team-protocol`, `database-porting`, `dev-tracking`, `coordination-board`. |
| **Deterministico** | `sql-dialect-scan.py`, `schema-diff.py`, `data-verify.py`, `migration-dryrun.py`. |
| **Modelli** | `sonnet`–`opus`, predefinito `sonnet`; `opus` per procedure memorizzate complesse. |
| **Criteri di fine** | Nessun costrutto del dialetto sorgente non convertito; `schema-diff.py` coerente con la mappa dei tipi; `data-verify.py` `pass` (conteggi, checksum, campioni). |
| **Limiti** | Mai migrazioni su database di produzione senza la procedura di rilascio e l'approvazione; mai dati reali in ambienti non autorizzati. |

**Strategia di migrazione dei dati** (scelta con l'utente): **a lotti con fermo** (semplice, richiede una finestra di inattività) oppure **doppia scrittura e sincronizzazione** (senza fermo, più complessa). La scelta viene registrata come decisione.

```yaml
---
name: database-porting
description: Ports Agentic Virtual Team databases between engines - schema and type mapping, SQL dialect conversion, stored procedures, data migration scripts - and verifies data with row counts, checksums and sample comparisons.
tools: Read, Grep, Glob, Bash, Write, Edit, Skill
disallowedTools: Agent
model: sonnet
skills:
  - team-protocol
  - database-porting
  - dev-tracking
  - coordination-board
  - induction-method
---
```

### 2.4 `PortEquivalenceVerifier`

| Voce | Contenuto |
|---|---|
| **Scopo** | Verificare in modo differenziale che la versione portata si comporti come l'originale. |
| **Quando si attiva** | Una volta per wave, a task finiti e prima dei revisori; di nuovo dopo ogni modifica al codice portato. |
| **Input** | Versione vecchia e nuova eseguibili; input registrati (anonimizzati) e generati; regole di normalizzazione delle uscite. |
| **Output** | Rapporto di equivalenza: differenze classificate (bug nel nuovo, bug del vecchio conservato, differenza accettata dall'utente). |
| **Skill** | `team-protocol`, `review-protocol`, `port-equivalence`. |
| **Strumenti** | `Read`, `Grep`, `Glob`, `Bash`, `Write` (solo rapporti e harness). `disallowedTools: Agent, Edit`. |
| **Deterministico** | `diff-harness.py`, `input-capture.py`, `diff-report.py`. |
| **Modelli** | `sonnet`–`opus`, predefinito `sonnet` (mai `haiku`: decide se un modulo si può dire portato). Tipi: `review`; `debug` per classificare differenze difficili. |
| **Criteri di fine** | Zero differenze, oppure ogni differenza classificata; quelle "bug nel nuovo" diventano rilievi `critical` o `important`. |
| **Limiti** | Non modifica né il vecchio né il nuovo codice; non accetta differenze al posto dell'utente. |

**Normalizzazione delle uscite** (configurabile per modulo): orari e identificativi generati sostituiti da segnaposto; ordinamento delle collezioni senza ordine garantito; tolleranza sui decimali (`porting.float_tolerance`); spazi e fine riga.

```yaml
---
name: port-equivalence-verifier
description: Verifies Agentic Virtual Team ports by differential testing - runs old and new versions on the same recorded and generated inputs, normalizes outputs and classifies every difference. Never edits code or accepts differences on the user's behalf.
tools: Read, Grep, Glob, Bash, Write
disallowedTools: Agent, Edit
model: sonnet
skills:
  - team-protocol
  - port-equivalence
---
```

---

## 3. Skill del gruppo

### 3.1 `code-porting`

Sezioni: principi del gruppo; insidie semantiche con esempi per coppia; test di caratterizzazione; idiomi della destinazione; cosa fare con i bug del sorgente; report.

Riferimenti: `references/<sorgente>-to-<destinazione>.md` (es. `python-to-go.md`, `java-to-kotlin.md`, `csharp-to-java.md`, `cobol-to-java.md`, `js-to-ts.md`, `vb6-to-csharp.md`) e `references/generic-pair.md` (modello per le coppie non previste).

| Script | Comando | Codici |
|---|---|---|
| `port-map.py` | `--source S --target T [--renames F]` | `SYMBOL_NOT_PORTED`, `SYMBOL_AMBIGUOUS`, `EXTRA_PUBLIC_SYMBOL` (avviso) |
| `api-surface-diff.py` | `--old O --new N` | `API_SIGNATURE_CHANGED`, `API_REMOVED`, `SIGNATURE_NOT_CHECKED` (`not_run`) |

### 3.2 `platform-porting`

Sezioni: lista di controllo per area (tabella 2.2); adattatori per piattaforma solo dove serve; matrice di build.

| Script | Comando | Codici |
|---|---|---|
| `platform-scan.py` | `--path P --targets windows,linux,macos,arm64` | `HARDCODED_PATH`, `SHELL_SPECIFIC`, `OS_API`, `ARCH_SPECIFIC`, `NATIVE_DEPENDENCY` (`not_run`: ogni occorrenza va valutata) |

### 3.3 `database-porting`

Sezioni: tabelle di conversione dei tipi; differenze di dialetto (paginazione, funzioni di data, stringhe, maiuscole/minuscole, valori nulli, transazioni, sequenze e identità); procedure memorizzate; collation e fusi; strategia di migrazione; verifica.

Riferimenti: `oracle-postgres.md`, `mssql-postgres.md`, `mysql-postgres.md`, `db2-postgres.md`, `generic-pair.md`.

| Script | Comando | Codici |
|---|---|---|
| `sql-dialect-scan.py` | `--path P --dialect oracle/mssql/mysql/db2 [--converted]` | `DIALECT_CONSTRUCT` (con conversione suggerita) |
| `schema-diff.py` | `--source S --target T --type-map M` | `TYPE_MISMATCH`, `COLUMN_MISSING`, `CONSTRAINT_MISSING` |
| `data-verify.py` | `--source A --target B --tables T [--sample N] [--key T=COL] [--null M]`, su due file SQLite o due cartelle CSV | `ROW_COUNT_MISMATCH`, `CHECKSUM_MISMATCH`, `SAMPLE_MISMATCH`, `NULL_AMBIGUOUS` (`not_run`) |

### 3.4 `port-equivalence`

Sezioni: progettazione dell'harness (punti di ingresso, ambienti isolati); input (registrati e anonimizzati, generati property-based, casi limite); normalizzazione; classificazione delle differenze; rapporto.

| Script | Comando | Codici |
|---|---|---|
| `diff-harness.py` | `--module M --inputs cartella [--normalize regole.yaml]`; i comandi sono in `porting.modules` (00 §9) | `OUTPUT_DIFFERS` (con numero di casi), `RUN_FAILED` |
| `input-capture.py` | `--source registrazione.jsonl --out cartella`; i dati personali si tolgono sempre | `PII_NOT_REMOVED` (blocca) |
| `diff-report.py` | `--results F [--classification C]` | `DIFFERENCE_OPEN`, `PORT_BUG`, `DIFFERENCE_ACCEPTED` (avviso), `OLD_BUG_PRESERVED` (nota) |

Una differenza accettata richiede la riga esatta `accept difference: …` in un'approvazione dell'utente; vale per quel caso, quell'ingresso, quei codici d'uscita e quelle uscite intere: per questo il rapporto elenca anche le altre differenze dello stesso caso. "Bug del vecchio conservato" si usa solo dove vecchio e nuovo rispondono uguale: se rispondono diverso è una differenza. Un `pass` dice sempre che cosa non è stato confrontato.

Nessuno script si collega a un database: `data-verify.py` legge esportazioni.

Parametri calibrabili: `porting.float_tolerance` (default `1e-9` relativo), `porting.inputs_per_module` (default 200).
