# Agentic Virtual Team — Fase 2E: porting

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** costruire `PortingLead` e i 4 agenti di porting, con 5 skill e 10 script nuovi; il plugin passa da 78 a 83 agenti su 99 e da 97 a 102 skill, e il comando `port` diventa completo.

**Architecture:** scheda in `agents/`, metodo in `skills/<skill>/SKILL.md`, logica in `lib/avt`, script sottili in `skills/<skill>/scripts/`. Si riusano `repoindex` (indice, import, simboli), `importrules.cycles`, `ddl.statements`, `migrations.scan_sql`, `piiscan`, `redact`, `tools.declared_command`, `servicemap`.

**Tech Stack:** Python ≥ 3.10, PyYAML, `sqlite3` della libreria standard, pytest. Nessun driver di database.

**Spec:** `docs/specs/agentic-virtual-team/07-porting.md` (tutto); `01-manager.md` §2.7; `00-formati-e-configurazione.md` §7, §9, §10, §12; documento principale §4.7, §7.4, §9.7, §17.12.

## Global Constraints

- Contratto degli script 00 §7: un solo JSON su stdout, stati `pass|fail|error|not_run`, uscite `0|1|2|3`. Strumento, linguaggio o formato non gestito è `not_run`, mai `pass`.
- Ciò che uno script non riconosce con certezza lo dichiara. Regole poche e severe: niente elenchi di eccezioni.
- Frontmatter degli agenti identico alla specifica.
- Ingressi ostili: tempo lineare, tetti espliciti, percorsi dentro la radice, testo ripulito con `redact` prima di stamparlo.
- Il comportamento si conserva, anche nei bug. Una differenza la accetta solo l'utente, con un'`APR`.
- Mai dati o database di produzione. Nessun dato personale scritto negli input registrati.
- Nessun agente costruttore fa commit o tocca `docs/`.

## Decisioni di questo piano

- **Q1 — Sorgente e destinazione stanno nella radice del progetto**, in due cartelle distinte. Un sorgente esterno si copia prima. L'indice resta uno solo, `contesto/indice-codice.json`: `port-map.py --source CARTELLA --target CARTELLA` e `module-order.py --path CARTELLA` ne leggono una parte. Indice assente o vecchio → `not_run`.
- **Q2 — Linguaggi.** Simboli e import si leggono solo per i linguaggi che `repo-index.py` analizza. Un file di un altro linguaggio è elencato come non letto e l'esito è `not_run`: l'ordine e la mappa si fanno a mano e si dichiara.
- **Q3 — `module-order.py`** restituisce livelli: prima i moduli senza dipendenze interne. Un ciclo è un solo gruppo da portare insieme. Import non risolti → avviso con il numero, perché l'ordine può essere sbagliato.
- **Q4 — `port-map.py`** confronta i nomi pubblici, resi uguali tra stili (`load_user`, `loadUser`, `LoadUser`). Un nome cambiato di proposito si dichiara nel file `--renames F` (YAML `vecchio: nuovo`); due simboli con lo stesso nome reso uguale sono `not_run`, non una scelta.
- **Q5 — `api-surface-diff.py`** confronta due file OpenAPI, oppure le firme di due cartelle dello stesso linguaggio, se è Python. Tra linguaggi diversi le firme non si confrontano: `not_run` con rimando a `port-map.py` e ai test di contratto.
- **Q6 — `platform-scan.py`** cerca percorsi assoluti, shell, API di sistema, istruzioni di architettura e librerie native in codice, non in commenti. Un'occorrenza è un rilievo da valutare (avviso), non un errore: l'esito `pass` vuol dire "nessuna trovata nei linguaggi letti" e gli altri si dichiarano.
- **Q7 — SQL.** `sql-dialect-scan.py` legge file `.sql`; l'SQL dentro il codice non si legge e si dichiara. `schema-diff.py` legge solo `CREATE TABLE` e `ALTER TABLE ... ADD`: un'altra istruzione che cambia lo schema è `not_run`. La mappa dei tipi è un file YAML obbligatorio; un tipo senza voce è `TYPE_MISMATCH`, mai un'ipotesi.
- **Q8 — `data-verify.py` non si collega ai database.** Confronta due file SQLite o due cartelle di esportazioni CSV con intestazione, una per tabella. L'esportazione la fa l'agente con il comando del progetto, su un database di prova. Così non passano credenziali dagli script. Conteggi, impronta indipendente dall'ordine delle righe, righe campione per chiave. Il valore nullo si dichiara con `--null TESTO`; senza, un campo vuoto è ambiguo e l'esito è `not_run`.
- **Q9 — `diff-harness.py --module M`** avvia solo i comandi dichiarati in `project.yaml`, `porting.modules.<M>.old` e `.new`, con `tools.declared_command`: niente comandi da riga di comando. L'ingresso arriva su stdin, un file per caso. Si confrontano stdout e codice d'uscita; stderr si confronta solo se dichiarato. Tempo massimo per caso, tetto di uscita. Se il vecchio comando fallisce su **tutti** i casi, o non ci sono casi, l'esito è `not_run`. Meno casi di `porting.inputs_per_module` → avviso.
- **Q10 — Vecchio instabile.** Ogni caso si esegue due volte sul vecchio: se le due uscite normalizzate differiscono il caso è `OLD_NOT_STABLE` e non conta come uguale.
- **Q11 — Normalizzazione.** Regole chiuse in YAML: `timestamps`, `uuids`, `unordered` (percorsi JSON), `float_tolerance`, `whitespace`. Niente espressioni regolari dell'utente. Ogni regola usata compare nel rapporto con il numero di sostituzioni. `NaN` è uguale solo a `NaN`.
- **Q12 — Differenze.** `diff-report.py` legge i risultati e un file di classificazioni: `bug nel nuovo`, `bug del vecchio conservato`, `accettata`. Dà `pass` solo con zero differenze aperte; `accettata` pretende un'`APR` positiva la cui domanda contiene la riga `accept difference: <modulo> sha256:<impronta delle differenze>`. `bug nel nuovo` è sempre `fail`. Risultati di comandi o ingressi diversi da quelli attuali sono vecchi: `not_run`.
- **Q13 — `input-capture.py`** legge registrazioni JSONL e scrive un file per caso solo dopo aver sostituito segreti e dati personali. Se dopo la sostituzione `piiscan` trova ancora qualcosa, non scrive nulla: `PII_NOT_REMOVED`. Lo stesso valore ha sempre lo stesso segnaposto dentro una registrazione. Dichiara che i nomi di persona non si riconoscono.
- **Q14 — Collegamento.** Nuovo flusso `references/flows/port.md` e profilo `port`. `PortEquivalenceVerifier` è un passo obbligatorio della wave prima dei revisori. `phase-gate.py` non cambia: l'esito di `diff-report.py` si registra come gli altri controlli.

## Review Focus

1. Vecchio e nuovo falliscono allo stesso modo perché manca una dipendenza: non è equivalenza (`RUN_FAILED`, mai `pass`).
2. Il nuovo stampa l'uscita giusta ma esce con un codice diverso: è una differenza.
3. Decimali grandi, `-0.0`, numeri interi oltre 2^53 e numeri scritti come testo: la tolleranza vale solo per numeri con la virgola.
4. Nomi con maiuscole diverse nello stesso modulo (`get` e `Get`): non si abbinano a caso.
5. CSV con a capo dentro le virgolette, chiavi duplicate, colonne in ordine diverso, codifica non UTF-8.

---

### Task 1: Piano di porting e porting del codice

**Agenti e skill:** `PortingLead` (`porting-plan`), `CodePorting` (`code-porting`, con riferimenti `python-to-go`, `java-to-kotlin`, `csharp-to-java`, `cobol-to-java`, `js-to-ts`, `vb6-to-csharp`, `generic-pair`).
**Files:** `lib/avt/{portorder,portmap,apisurface}.py`; `skills/porting-plan/scripts/module-order.py`; `skills/code-porting/scripts/{port-map,api-surface-diff}.py`; `tests/test_{portorder,portmap,apisurface}.py`.

- [ ] Test che falliscono: ciclo di tre moduli; import non risolto; linguaggio non letto; `get`/`Get`; rinomina dichiarata verso un simbolo assente; parametro tolto, reso obbligatorio, cambiato di posto; operazione OpenAPI rimossa.
- [ ] Implementazione (Q1-Q5), skill, agenti, test verdi.

### Task 2: Piattaforma e database

**Agenti e skill:** `PlatformPorting` (`platform-porting`), `DatabasePorting` (`database-porting`, con riferimenti `oracle-postgres`, `mssql-postgres`, `mysql-postgres`, `db2-postgres`, `generic-pair`).
**Files:** `lib/avt/{platformscan,sqldialect,schemadiff,dataverify}.py`; `skills/platform-porting/scripts/platform-scan.py`; `skills/database-porting/scripts/{sql-dialect-scan,schema-diff,data-verify}.py`; `tests/test_{platformscan,sqldialect,schemadiff,dataverify}.py`.

- [ ] Test che falliscono: percorso in un commento; costrutto dentro una stringa SQL; tipo senza voce nella mappa; vincolo mancante; istruzione non letta; righe in ordine diverso; una riga duplicata al posto di un'altra; nullo contro vuoto; punto 5 di Review Focus.
- [ ] Implementazione (Q6-Q8), skill, agenti, test verdi.

### Task 3: Equivalenza

**Agenti e skill:** `PortEquivalenceVerifier` (`port-equivalence`).
**Files:** `lib/avt/{equivalence,normalize,inputcapture}.py`; `skills/port-equivalence/scripts/{diff-harness,input-capture,diff-report}.py`; `tests/test_{equivalence,normalize,inputcapture}.py`.

- [ ] Test che falliscono: punti 1-3 di Review Focus; vecchio instabile; nessun caso; comando non dichiarato; differenza accettata senza `APR`, con `APR` negativa, con `APR` per altre differenze; risultati vecchi; email e segreto negli ingressi.
- [ ] Implementazione (Q9-Q13), skill, agente, test verdi.

### Task 4: Collegamento e verifica finale

**Files:** `skills/port/SKILL.md`, `skills/orchestrate-flow/**`, `lib/avt/assignments.py`, `README.md`, `tests/test_plugin_structure.py`, `tests/test_contract_all_scripts.py`, specifiche 00, 01, 07, documento principale 15.4.

- [ ] Collegamento (Q14), catalogo dei codici, chiavi `porting.modules`, conteggi (83 agenti, 102 skill, 10 comandi completi e 5 segnaposto).
- [ ] Suite completa verde; `claude plugin validate`; due revisioni finali (codice e sicurezza; uso reale: un modulo Python portato in JavaScript con un errore voluto, uno equivalente, una differenza accettata).
