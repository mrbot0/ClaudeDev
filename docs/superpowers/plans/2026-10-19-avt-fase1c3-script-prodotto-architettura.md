# Agentic Virtual Team — Piano 1C-3: script di Prodotto, Architettura e piano delle wave — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Realizzare i 17 script che `tests/pending-scripts.yaml` assegna al piano 1C-3 (documento dei requisiti e sua qualità, modello dell'architettura, ADR, confronto delle alternative, contratti API, piano delle wave) e togliere dalle skill la riserva "in consegna nel piano 1C-3".

**Architecture:** Come nei piani 1C-1 e 1C-2: ogni script è un involucro sottile (`argparse` + `avt.result.run_cli`) sopra un modulo di `lib/avt/` che si testa direttamente. Tre letture condivise, scritte una volta: `avt.requirements` (documento dei requisiti, usato da 10 script e da `journal.py`), `avt.archmodel` (modello C4 in Mermaid o Structurizr DSL) e `avt.openapi` (contratti OpenAPI con `$ref` locali). Il piano delle wave riusa `avt.waves` del piano 1C-1. Gli strumenti esterni (Spectral, oasdiff) sono adattatori facoltativi: senza di essi valgono le regole interne.

**Tech Stack:** Python ≥ 3.10 (libreria standard + PyYAML 6), pytest 8; facoltativi a runtime `spectral` e `oasdiff` sul `PATH`.

**Spec:** `docs/specs/agentic-virtual-team/03-prodotto-requisiti-business.md` (§1 `RequirementsElicitation` e `RequirementsQuality`, §4.1-4.2), `docs/specs/agentic-virtual-team/04-architettura.md` (§1, §3.1, §3.3), `docs/specs/agentic-virtual-team/05-sviluppo.md` (§3.1 `WavePlanner`, §5.1), `docs/specs/agentic-virtual-team/00-formati-e-configurazione.md` (§3.12, §4, §5.1-5.2, §7, §12.2). In caso di conflitto vince la spec, salvo le decisioni H1-H15 qui sotto e quelle dei piani precedenti (D1-D10 del piano 1B, E1-E12 e R1-R12 del piano 1C-1, F1-F14 del piano 1C-2).

**Piani della fase 1:** 1A, 1B, 1C-1 e 1C-2 fatti (su `main` a `085446a`, 841 test); **1C-3 questo piano**; 1C-4 Sviluppo e Qualità e livelli 2-4 di `run-checks.py`; 1D spec v5.0.0; 1E progetto pilota e profilo Ollama.

**Ramo:** `feat/avt-fase1c3` da `main`. Tutti i comandi `pytest` si lanciano dalla radice del repository (`python -m pytest ...`).

## Global Constraints

- Plugin: cartella `plugins/agentic-virtual-team/`; i percorsi di questo piano sono relativi a quella cartella salvo indicazione.
- Python ≥ 3.10; esecuzione con libreria standard + `PyYAML>=6.0`; pytest solo per i test; nessun test richiede `spectral` o `oasdiff`; file UTF-8 senza BOM, fine riga `\n`.
- Script: un solo JSON su stdout `{"tool","version","status","summary","details","duration_ms", ...extra}`; `status` `pass|fail|error|not_run` → uscita 0|1|2|3; `not_run` ed `error` non valgono mai come `pass`; `details[].code` MAIUSCOLO con `_`; `message`/`summary` in italiano; diagnostica solo su stderr.
- Regola degli stati (R16 del piano 1A): controllo non superato o operazione rifiutata su input valido = `fail`; guasto di strumento, di stato o di configurazione = `error`; prerequisito o strumento mancante = `not_run`. Un input che lo script non sa leggere non produce mai un traceback: `run_cli` lo trasforma in `INTERNAL_ERROR`, ma i casi prevedibili (file assente, YAML o JSON non valido, campo del tipo sbagliato) hanno il loro codice.
- Struttura di uno script: come `skills/user-checkpoint/scripts/approval.py` (`sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))`, `TOOL`, `VERSION = "1.0.0"`, `handler(args) -> Result`, `main()` con `run_cli`); `--root` prima del sottocomando; radice da `avt.paths.project_root(args.root)`.
- Gli script non modificano file, salvo i comandi di scrittura dichiarati in questo piano: `req-id.py next` (contatore degli ID) e `adr.py new|supersede`. Le scritture usano `avt.locking.atomic_write_text` o `entries.write_entry`, sotto `file_lock`; gli ID nuovi vengono da `avt.ids.next_id`.
- Percorsi passati come argomenti sono relativi alla radice del progetto oppure assoluti; i file di input si leggono e basta. Ogni file di input più grande di `MAX_INPUT_BYTES = 5 * 1024 * 1024` → `fail` `INPUT_TOO_LARGE` senza leggerlo; file assente → `fail` con il codice dello script (`REQUIREMENTS_NOT_FOUND`, `MODEL_NOT_FOUND`, `CONTRACT_NOT_FOUND`, `INPUT_NOT_FOUND`, `WAVES_NOT_FOUND`).
- Un ID ricevuto come argomento (`ADR-n`, prefisso di `req-id.py`) si controlla con `avt.ids.ID_PATTERN` e il prefisso atteso **prima** di costruire un percorso: altrimenti `ARGS_INVALID` e nessun file toccato (lezione della revisione finale del piano 1C-2).
- YAML sempre con `yaml.safe_load`; le strutture lette (contratti, alternative) si visitano con un tetto di nodi `MAX_NODES = 200_000` e senza seguire due volte lo stesso oggetto (protezione dagli alias YAML a cascata e dai `$ref` circolari); oltre il tetto → `fail` `INPUT_TOO_LARGE`.
- Nessuna rete: i `$ref` esterni (`http(s)://`, altri file) non si seguono. Gli strumenti esterni si lanciano con `subprocess.run([...], shell=False, timeout=120, capture_output=True)`; strumento assente → regole interne (motore `auto`) oppure `not_run` (motore esplicito); uscita illeggibile o tempo scaduto → `error` `TOOL_FAILED`.
- Orario sempre da `avt.clock.now()` (`AVT_NOW` nei test); date ISO 8601 con fuso.
- Parametri sempre da `avt.config.load_parameters(root, profilo)` (profilo da `avt.scheduler.profile(root)`), salvo le costanti dichiarate in questo piano.
- Ogni script nuovo entra in `SCRIPTS` e `READ_ONLY_COMMANDS` di `tests/test_contract_all_scripts.py` e lascia `tests/pending-scripts.yaml` nello stesso commit; la skill che lo cita perde la frase "in consegna nel piano 1C-3" quando l'ultimo dei suoi script è fatto.
- Una skill che cita un comando di script usa la forma esatta: `python "${CLAUDE_PLUGIN_ROOT}/skills/<skill>/scripts/<script>.py" --root "${CLAUDE_PROJECT_DIR}" <sottocomando> ...`.
- Commit in formato Conventional Commits con la riga `Co-Authored-By` del modello che ha scritto il commit.

## Decisioni di questo piano

- **H1 — Lettura del documento dei requisiti.** `avt.requirements.parse_text(text, where) -> Document` legge il formato di 00 §4: titoli `## ` (sezioni, confrontati senza maiuscole e senza numero iniziale `1.`); un requisito è un titolo `### <ID> — <titolo>` (separatore `—`, `–` o `-`) con `ID` che rispetta `^(REQ|NFR)-\d{4}$`; i campi sono le righe `- **<Etichetta>:** <valore>` fino al titolo successivo, e le righe di elenco più rientrate sotto un campo ne sono le voci (i criteri di accettazione). I commenti HTML `<!-- ... -->` si tolgono dai valori prima di ogni controllo. Un titolo `### ` il cui primo token somiglia a un ID (`(REQ|NFR)[-_ ]?\d+`, maiuscole o no) ma non rispetta il formato → `ID_FORMAT` (problema del documento, non requisito). Un `REQ` fuori da `Requisiti funzionali` o un `NFR` fuori da `Requisiti non funzionali` → `ID_FORMAT` con il motivo. Lo stato di un requisito è il valore di `Stato` in minuscolo (vuoto se manca); `rimosso` resta definito ma non è "attivo". `Glossario`: termini da righe `- **Termine:** definizione` o da tabelle a due colonne (la prima riga è l'intestazione). BOM e `\r\n` si accettano. Campo facoltativo nuovo `Interfaccia` (`API`, `UI`, `nessuna`) usato da `api-trace.py` (H10), da aggiungere a `references/template-requisiti.md`.
- **H2 — `req-doc.py validate <file>`.** Codici: `SECTION_MISSING` (una per sezione delle 9 di 00 §4.1 assente), `SECTION_ORDER` (tutte presenti ma in altro ordine), `ID_DUPLICATE`, `ID_FORMAT`, `NO_ACCEPTANCE_CRITERIA` (`REQ` non `rimosso` senza almeno una voce sotto `Criteri di accettazione`), `NFR_NOT_MEASURABLE` (`NFR` non `rimosso` con `Misura` assente o senza un numero seguito da un'unità: regex `\d+(?:[.,]\d+)?\s*(?:%|[^\W\d_]+(?:/[^\W\d_]+)?)`), `NFR_NO_VERIFICATION` (`Come si verifica` assente o vuoto). Ogni problema è `fail`. Extra: `{"requirements": n, "nfr": n}`.
- **H3 — `req-id.py next REQ|NFR`.** Restituisce `ids.next_id(prefisso, root)` (extra `{"id"}`); prefisso diverso → `ARGS_INVALID`. Se il documento `progetto/requisiti/requisiti.md` esiste e contiene già un ID uguale o più alto, il contatore si porta oltre il massimo (sotto lo stesso lock di `next_id`) prima di assegnare: un ID non collide mai con uno scritto a mano.
- **H4 — `req-diff.py <A> <B>`.** Ogni argomento è un intero `N` (→ `progetto/requisiti/versioni/vN.md`), la parola `corrente` (→ `progetto/requisiti/requisiti.md`) o un percorso. Uscita `{"added": [ID], "removed": [ID], "modified": [{"id", "fields": [etichette cambiate, "titolo" se cambia]}]}`; un requisito passato a `rimosso` è in `removed`; stato sempre `pass`.
- **H5 — `req-lint.py <file>`.** Si controllano i valori dei campi `Descrizione`, `Criteri di accettazione`, `Misura`, `Come si verifica` di ogni requisito non `rimosso` e il testo di `Scenari`; mai `Priorità` (i valori MoSCoW `Should`/`Could` non sono verbi deboli), i titoli, i commenti HTML, `Glossario`, `Fuori ambito`, `Domande aperte`. `TBD_FOUND`: `TBD`, `TODO`, `da definire`, `???`, `XXX`. `WEAK_VERB`: `WEAK_VERBS = ("dovrebbe", "dovrebbero", "potrebbe", "potrebbero", "sarebbe", "should", "could", "might", "may")`. `AMBIGUOUS_TERM`: le voci di `requirements.ambiguous_lexicon` (senza l'annotazione tra parentesi) che non sono già in `TBD_FOUND` o `WEAK_VERB`; una parola si segnala con un solo codice. Ricerca senza maiuscole, a confini di parola. `NUMBER_WITHOUT_UNIT`: in `Misura` e nelle righe con un confronto (`≤ ≥ < > =`, `entro`, `al massimo`, `almeno`, `meno di`, `più di`, `within`, `at most`, `at least`, `less than`, `more than`), un numero non seguito da un'unità secondo la regex di H2, esclusi ID (`[A-Z]+-\d+`), date (`\d{1,2}/\d{1,2}/\d{2,4}`, ISO) e percentili scritti `95°`. `where` = `<file>:<riga>`; testo citato troncato a 80 caratteri. Ogni rilievo → `fail`.
- **H6 — `req-coverage.py <file> [--tags t1,t2]`.** Categorie richieste sempre: `BASE_CATEGORIES = ("prestazioni", "sicurezza", "disponibilità", "usabilità", "manutenibilità")`; in più per tag: `TAG_CATEGORIES = {"pii": ("privacy", "conformità"), "payments": ("sicurezza", "conformità", "disponibilità"), "security": ("sicurezza",), "hot_path": ("prestazioni",), "ui": ("accessibilità", "usabilità"), "porting": ("portabilità",)}`; tag sconosciuto → `ARGS_INVALID`. Una categoria è coperta da un `NFR` non `rimosso` con quella `Categoria` (senza maiuscole). Una categoria mancante → `NFR_CATEGORY_MISSING` con la categoria nel `where` → `fail`. Extra `{"required", "covered", "missing"}`.
- **H7 — `req-refs.py <file>`.** `UNDEFINED_ID`: un `REQ-`/`NFR-` citato nel testo (fuori dai titoli dei requisiti) che il documento non definisce. `UNDEFINED_TERM`: un termine di dominio scritto in corsivo (`*termine*` o `_termine_`, non grassetto) nei campi dei requisiti o negli `Scenari` che non è nel `Glossario` (confronto senza maiuscole e spazi compressi). La convenzione del corsivo va scritta in `references/template-requisiti.md`. Ogni rilievo → `fail`.
- **H8 — `req-dup.py <file> [--threshold X]`.** Somiglianza di Jaccard tra le parole (minuscole, almeno 3 lettere, regex di `avt.lessons`) di titolo + `Descrizione` + criteri di due `REQ`, o titolo + `Misura` di due `NFR`, non `rimossi`; coppie con valore ≥ soglia (`--threshold`, altrimenti il parametro nuovo `requirements.duplicate_threshold`, default `0.80` in `avt.defaults`); `NEAR_DUPLICATE` per coppia con `where` = `"REQ-a,REQ-b"` e il valore nel messaggio → `fail`. Soglia fuori da `(0, 1]` → `ARGS_INVALID`. La funzione di somiglianza è `avt.lessons.jaccard(a: set[str], b: set[str]) -> float`, resa pubblica in questo piano e usata anche da `lessons.dedupe` (nessuna copia).
- **H9 — Modello dell'architettura.** `avt.archmodel.parse_text(text, fmt, where) -> Model` riconosce due formati dall'estensione. **Mermaid C4** (`.mmd`, prima riga non vuota `C4Context|C4Container|C4Component`): elementi `Person`, `Person_Ext`, `System`, `System_Ext`, `SystemDb`, `SystemDb_Ext`, `SystemQueue`, `Container`, `ContainerDb`, `ContainerQueue`, `Container_Ext`, `Component`, `ComponentDb`, `ComponentQueue`, `Component_Ext` nella forma `Nome(alias, "etichetta", ...)`; confini `Boundary`, `Enterprise_Boundary`, `System_Boundary`, `Container_Boundary` con `{ ... }` (un `System_Boundary` è un elemento di tipo `system`, un `Container_Boundary` di tipo `container`); relazioni `Rel`, `BiRel`, `Rel_U|Rel_D|Rel_L|Rel_R|Rel_Up|Rel_Down|Rel_Left|Rel_Right|Rel_Back` `(da, a, "etichetta", ...)`; tag da `$tags="a,b"`; le righe di stile (`UpdateElementStyle`, `UpdateRelStyle`, `UpdateLayoutConfig`, `title`) e i commenti `%%` si ignorano. **Structurizr DSL** (`.dsl`): `alias = person|softwareSystem|container|component "nome" ["descrizione" ["tecnologia"]] [{ ... }]`, relazioni `a -> b ["etichetta"]`, `tags "a,b"` dentro il blocco dell'elemento; i blocchi `views`, `styles`, `configuration`, `properties` si saltano interi; commenti `//`, `#` e `/* */`. I requisiti di un elemento sono gli ID `REQ-nnnn`/`NFR-nnnn` presenti nelle sue stringhe (etichetta, descrizione) e nei suoi tag. `Model = {format, elements: {alias: Element(alias, kind, label, external, parent, tags, requirements, line)}, relations: [(da, a, riga)], problems: [Detail]}`; `kind` ∈ `person|system|container|component`.
- **H10 — Controlli sul modello e sui contratti.** `arch-model-validate.py <modello>`: `PARSE_ERROR` (estensione sconosciuta, intestazione Mermaid mancante, parentesi o graffe non bilanciate, stringa non chiusa, istruzione non riconosciuta, con `where` = riga), `ELEMENT_UNDEFINED` (relazione verso un alias non definito), `ELEMENT_DUPLICATE` (alias definito due volte) → `fail`; extra `{"format", "elements", "relations"}`. `trace-matrix.py --requirements R --model M`: i **componenti** sono gli elementi non esterni di tipo `container` o `component` (se il modello non ne ha, quelli di tipo `system`); `REQ_UNCOVERED` per ogni requisito non `rimosso` che nessun componente cita; `COMPONENT_ORPHAN` per ogni componente che non cita requisiti e non contiene un componente che li cita → `fail`; con problemi di lettura del modello nessuna matrice (`matrix == {}`); extra `{"matrix": {ID: [alias]}, "uncovered", "orphans"}`. `api-trace.py --contract C --requirements R`: gli ID di un'operazione vengono da `x-requirements` (lista) e dagli ID in `summary`/`description`; `ENDPOINT_WITHOUT_REQ` per un'operazione senza ID; `REQ_WITHOUT_ENDPOINT` per un requisito non `rimosso` con `Interfaccia` che contiene `API` (senza maiuscole) e nessuna operazione che lo cita; un ID citato che il documento non definisce → `UNDEFINED_ID` (`warning`); extra `{"endpoints": [{"method", "path", "requirements"}]}`.
- **H11 — ADR.** `adr.py new --title T [--requirements ID,ID]` scrive `progetto/adr/ADR-nnnn.md` (ID da `next_id("ADR")`) con il frontmatter di 00 §3.12 (`status: proposed`, `author: ArchitectureModeling`, `requirements` dalla lista, vuota se assente; un ID non nel formato `(REQ|NFR)-\d{4}` → `ARGS_INVALID`), corpo `# <ID> — <T>` e le 4 sezioni vuote `## Contesto`, `## Decisione`, `## Alternative considerate`, `## Conseguenze`; titolo vuoto → `ARGS_INVALID`. `list` → `adrs: [{"id", "status", "title", "requirements", "supersedes", "superseded_by"}]` in ordine di ID (un file illeggibile → `warning` `ADR_UNREADABLE`, la lista continua). `supersede ADR-n --by ADR-m`: entrambi devono esistere (`ADR_NOT_FOUND`); `n == m` → `ARGS_INVALID`; `n` già `superseded` → `fail` `ADR_ALREADY_SUPERSEDED`; `m` non `proposed` → `fail` `ADR_ACTIVE_IMMUTABLE` (un ADR approvato non si modifica, nemmeno per aggiungere `supersedes`); altrimenti `n` diventa `status: superseded` con `superseded_by: ADR-m` e `m` riceve `supersedes: [ADR-n]`, entrambe le scritture sotto un solo `file_lock` della cartella `adr`. Se `entries.validate_entry` non ammette `supersedes`/`superseded_by` per il tipo `adr`, si aggiungono come campi facoltativi in `entries`.
- **H12 — `options-score.py --options F --weights G`.** `F`: `options: [{id, name, ratings: {criterio: {value: 1..5, reason: testo}}}]`; `G`: `weights: {criterio: numero}`. Controlli: `|somma dei pesi − 1| > 0.001` → `WEIGHTS_NOT_NORMALIZED`; peso negativo → `WEIGHTS_NOT_NORMALIZED`; valutazione senza `reason` non vuota → `RATING_WITHOUT_REASON`; `value` non intero tra 1 e 5 → `RATING_INVALID`; criterio pesato senza valutazione in un'alternativa → `RATING_MISSING`; tutti `fail` e nessun punteggio; una valutazione su un criterio non pesato → `RATING_UNWEIGHTED` (`warning`). Punteggio = Σ peso × valore, arrotondato a 3 decimali; uscita `scores: [{"id", "name", "score", "contributions": {criterio: peso × valore}}]` in ordine decrescente (a parità, per `id`) e `best` (lista degli `id` col punteggio massimo, più di uno in caso di parità).
- **H13 — Contratti OpenAPI.** `avt.openapi.load(root, arg) -> dict` (YAML o JSON con `safe_load`; non è una mappa o manca `openapi` → `fail` `CONTRACT_INVALID`; c'è `asyncapi` → `not_run` `CONTRACT_FORMAT_UNSUPPORTED`); `resolve(doc, node, depth)` segue solo i `$ref` locali `#/...` con insieme dei riferimenti visitati (un ciclo restituisce il nodo senza espanderlo). `openapi-lint.py <contratto> [--engine auto|internal|spectral]` (default `auto`: Spectral se `shutil.which("spectral")`, altrimenti regole interne; il motore usato è nell'extra `engine`). Regole interne: `openapi` non `3.x`, `info.title` o `info.version` mancanti, `paths` assente, operazione senza `responses`, `operationId` duplicato, parametro di percorso `{x}` non dichiarato `in: path` con `required: true`, `$ref` locale che non si risolve → `LINT_ERROR`; operazione senza `operationId` o senza `summary`/`description`, `$ref` esterno (non seguito) → `LINT_WARNING`; contenuto di `requestBody` o di una risposta `2xx` senza `example`, `examples` o `example` nello schema → `EXAMPLE_MISSING`. Stato `fail` se c'è almeno un `LINT_ERROR` o `EXAMPLE_MISSING`, altrimenti `pass`. Adattatore Spectral: `spectral lint <file> -f json`; `severity` 0 → `LINT_ERROR`, 1 → `LINT_WARNING`, 2-3 ignorate; `where` = il `path` del nodo unito con `.`.
- **H14 — Modifiche incompatibili.** `api-breaking.py <vecchio> <nuovo> [--engine auto|internal|oasdiff]` (oasdiff: `oasdiff breaking <vecchio> <nuovo> -f json`, ogni voce di livello `ERR` → una modifica). Regole interne, ognuna una voce `{"rule", "method", "path", "detail"}`: `PATH_REMOVED`, `OPERATION_REMOVED`, `PARAM_REQUIRED_ADDED` (parametro nuovo obbligatorio o facoltativo diventato obbligatorio), `REQUEST_BODY_REQUIRED` (corpo diventato obbligatorio), `REQUEST_PROPERTY_REQUIRED_ADDED` (proprietà nuova in `required` dello schema della richiesta), `RESPONSE_REMOVED` (codice `2xx` tolto), `RESPONSE_PROPERTY_REMOVED` (proprietà tolta dallo schema di una risposta `2xx`), `TYPE_CHANGED` (tipo di un parametro o di una proprietà cambiato). Gli schemi si confrontano con i `$ref` locali risolti fino a profondità 10. Ogni modifica è un `Detail("BREAKING_CHANGE", "error", "<rule>: <detail>", "<METHOD> <path>")` → `fail`; extra `changes`.
- **H15 — Piano delle wave.** Le regole sui grafi stanno in `avt.waveplan` (sopra `avt.waves`, che resta l'unico lettore dei file di wave). `wave-validate.py --waves D --requirements R` legge `D/wave-*.md` (`D` default `docs/waves`); un file che `waves.parse_wave` rifiuta → `WAVE_INVALID` (`fail`) e gli altri si controllano lo stesso. Codici: `DEPENDENCY_CYCLE` (ciclo in `depends_on`, anche su sé stessa, con il ciclo nel messaggio), `DEPENDENCY_UNKNOWN` (wave in `depends_on` che non esiste), `WAVE_FILE_OVERLAP` (stesso file — `crea` + `modifica` + `test`, normalizzato in POSIX senza `./` iniziale — in due task della stessa wave), `IFACE_NOT_PRODUCED` (voce `Usa` senza task produttore tra parentesi, produttore inesistente, produttore in una wave che non è tra le dipendenze transitive della wave che usa, o nome — il primo identificatore `[A-Za-z_][\w.]*` della voce — assente dalle voci `Produce` del produttore), `REQ_NOT_COVERED` (requisito con `Stato: approvato` che nessun task cita), `TASK_WITHOUT_TEST` (task senza file `test`), `TASK_WITHOUT_EXIT` (task senza passi `- [ ]`, oppure wave senza una sezione `## Controllo di uscita` non vuota, con `where` = file della wave), `WAVE_TOO_LARGE` (task oltre `wave.max_tasks`); tutti `fail`. Un task che cita un ID che il documento non definisce → `UNDEFINED_ID` (`warning`); se `D/00-indice.md` esiste e il suo `waves` non coincide con le wave trovate → `WAVE_INDEX_MISMATCH` (`warning`). `wave-graph.py --waves D`: grafo Mermaid `graph TD` (un nodo `Wnn["Wnn <name> (<n> task)"]` per wave, un arco `dipendenza --> wave`, classe `critical` sui nodi del percorso critico) e `critical_path` = cammino con più task in totale (a parità, la sequenza minore in ordine di ID); ciclo → `fail` `DEPENDENCY_CYCLE` senza grafo; extra `{"mermaid", "critical_path"}`; nessun file scritto (il grafo nell'indice lo copia il `WavePlanner`). `wave-size.py --waves D`: per ogni wave, `plan_lines` = righe non vuote delle sezioni dei task il cui codice è misurabile, `code_lines` = righe non vuote dei file `crea` + `modifica` (non i test) che esistono già sotto la radice; un task senza nessun file esistente non è misurabile; `ratio = plan_lines / code_lines` (nullo se la wave non ha task misurabili); `PLAN_TOO_LONG` (`fail`) se `ratio > wave.max_plan_to_code_ratio`; nessuna wave misurabile → `not_run` `CODE_NOT_AVAILABLE` (il controllo si ripete dopo l'implementazione); extra `waves: [{"id", "plan_lines", "code_lines", "ratio"}]`.

## Lacune della spec segnalate (da riportare in 1D)

- **G15** 03 §4.2 non dice quali categorie di `NFR` richiede `req-coverage.py` né come i tag le cambiano: H6 fissa `BASE_CATEGORIES` e `TAG_CATEGORIES` come costanti, da valutare come parametri.
- **G16** 03 §4.2 non dice come si riconosce un "termine" per `UNDEFINED_TERM`: H7 introduce la convenzione del corsivo.
- **G17** 04 §3.1 non dice come un componente del modello C4 si collega ai requisiti: H9 usa gli ID scritti nelle stringhe dell'elemento.
- **G18** 04 §3.3 parla di "requisiti con interfaccia" senza un campo che lo dica: H1 aggiunge il campo facoltativo `Interfaccia`.
- **G19** 05 §5.1 non dice come stimare il codice prima che esista: H15 misura `wave-size.py` sui file già presenti e dà `not_run` altrimenti.
- **G20** La soglia di `req-dup.py` non è tra i parametri di 00 §12.2: H8 aggiunge `requirements.duplicate_threshold` (0.80).

## Review Focus

1. **Documento dei requisiti scritto a mano con varianti**: `### REQ-12 — …`, `### req-0012 - …` (trattino invece di lineetta), un `NFR` nella sezione dei funzionali, righe `\r\n` e BOM, campi in altro ordine, `Criteri di accettazione:` con testo sulla stessa riga e nessuna voce: ogni variante è riconosciuta oppure segnalata (`ID_FORMAT`, `NO_ACCEPTANCE_CRITERIA`), mai un requisito ignorato in silenzio che fa passare la validazione (Task 1).
2. **Parole MoSCoW e commenti del modello**: `Priorità: Should`, `<!-- Must | Should | Could | Won't -->` e `<!-- bozza | da chiarire | … -->` non producono `WEAK_VERB`, `AMBIGUOUS_TERM` o `TBD_FOUND`; "sicuro" in "accesso sicuro" sì (Task 3).
3. **Contratti ostili o enormi**: `$ref` circolare (`A → B → A`), alias YAML a cascata (dieci livelli che moltiplicano per dieci), `$ref` a `https://…`, file da 6 MB: nessun blocco, nessuna rete, nessun `RecursionError`, esito `INPUT_TOO_LARGE` o rilievo esplicito (Task 10, 11).
4. **Wave con dipendenze sbagliate**: ciclo `W01 → W02 → W01`, wave che dipende da sé stessa, `depends_on` verso una wave inesistente, interfaccia prodotta da un task della stessa wave: `DEPENDENCY_CYCLE`, `DEPENDENCY_UNKNOWN`, `IFACE_NOT_PRODUCED`, mai un ciclo infinito (Task 13, 14).
5. **ID passati come argomenti**: `adr.py supersede ../../x --by ADR-0002`, `supersede ADR-0001 --by ADR-0001`, `req-id.py next ../REQ`: `ARGS_INVALID` e nessun file scritto o letto fuori da `progetto/adr/` (Task 1, 8).

---

## Struttura dei file

```
plugins/agentic-virtual-team/
├── lib/avt/
│   ├── requirements.py      # documento dei requisiti (Task 1)
│   ├── reqcheck.py          # validate, next id, diff, lint, coverage, refs, dup (Task 1-5)
│   ├── archmodel.py         # modello C4 Mermaid / Structurizr e traccia (Task 6-7)
│   ├── adr.py               # ADR (Task 8)
│   ├── options.py           # confronto pesato (Task 9)
│   ├── openapi.py           # lettura, lint, modifiche incompatibili, traccia (Task 10-12)
│   └── waveplan.py          # validazione, grafo, proporzione delle wave (Task 13-14)
├── skills/
│   ├── requirements-elicitation/scripts/req-doc.py, req-id.py, req-diff.py          (Task 1, 2)
│   ├── requirements-quality/scripts/req-lint.py, req-coverage.py, req-refs.py, req-dup.py  (Task 3-5)
│   ├── architecture-design/scripts/arch-model-validate.py, trace-matrix.py, adr.py, options-score.py  (Task 6-9)
│   ├── api-design/scripts/openapi-lint.py, api-breaking.py, api-trace.py            (Task 10-12)
│   └── wave-planning/scripts/wave-validate.py, wave-graph.py, wave-size.py          (Task 13, 14)
└── tests/
    ├── test_requirements.py, test_reqcheck.py, test_archmodel.py, test_adr.py, test_options.py,
    ├── test_openapi.py, test_waveplan.py
    └── reqfactory.py        # documenti, contratti e wave d'esempio generati dai test (Task 1, 10, 13)
```

`tests/reqfactory.py` (Task 1, poi esteso) espone `make_requirements(reqs: list[dict], nfrs: list[dict], sections: list[str] | None = None, glossary: dict | None = None) -> str` che scrive il documento nel formato di 00 §4; il Task 10 aggiunge `make_openapi(paths: dict, **extra) -> dict` e il Task 13 `make_wave(id: str, depends_on: list[str], tasks: list[dict], **meta) -> str`.

---

### Task 1: Documento dei requisiti, `req-doc.py` e `req-id.py`

**Files:**
- Create: `lib/avt/requirements.py`, `lib/avt/reqcheck.py`, `skills/requirements-elicitation/scripts/req-doc.py`, `skills/requirements-elicitation/scripts/req-id.py`, `tests/reqfactory.py`
- Modify: `lib/avt/journal.py` (`_requirement_ids` usa `requirements.defined_ids`), `skills/requirements-elicitation/SKILL.md`, `skills/requirements-elicitation/references/template-requisiti.md` (campo `Interfaccia`, corsivo per i termini), `tests/pending-scripts.yaml`, `tests/test_contract_all_scripts.py`
- Test: `tests/test_requirements.py`, `tests/test_reqcheck.py`

**Interfaces:**
- Consumes: `ids.next_id`, `ids.ID_PATTERN`, `paths.area_path(root, "requisiti")`, `locking.file_lock`.
- Produces:
  - `requirements.REQUIRED_SECTIONS: tuple[str, ...]` (le 9 di 00 §4.1, alla lettera), `requirements.ID_RE = re.compile(r"^(REQ|NFR)-\d{4}$")`, `requirements.MAX_INPUT_BYTES = 5 * 1024 * 1024`.
  - `@dataclass Requirement(id: str, kind: str, title: str, section: str, fields: dict[str, str], items: dict[str, list[str]], line: int)` con le proprietà `status -> str` e `active -> bool` (`status != "rimosso"`).
  - `@dataclass Document(where: str, sections: list[tuple[str, int]], requirements: list[Requirement], glossary: dict[str, str], problems: list[Detail], lines: list[str])`.
  - `requirements.parse_text(text: str, where: str) -> Document`; `requirements.load(root: Path, arg: str) -> Document` (`REQUIREMENTS_NOT_FOUND`, `INPUT_TOO_LARGE` come `AvtError` con `status="fail"`); `requirements.defined_ids(doc: Document) -> set[str]`; `requirements.section_text(doc: Document, title: str) -> list[tuple[int, str]]` (righe di una sezione con il numero di riga).
  - `reqcheck.validate(doc: Document) -> list[Detail]` (H2); `reqcheck.next_requirement_id(root: Path, prefix: str) -> str` (H3).
  - CLI: `req-doc.py validate <file>` → `pass`/`fail`, extra `{"requirements", "nfr"}`; `req-id.py next REQ|NFR` → extra `{"id"}`.

- [ ] **Step 1: Test che falliscono** (`tests/test_requirements.py`, `tests/test_reqcheck.py`, documenti da `reqfactory.make_requirements`):
  - `test_parse_example_of_spec`: il testo di 00 §4.2 (REQ-0012 e NFR-0004 dentro le 9 sezioni) → 2 requisiti; `REQ-0012.items["Criteri di accettazione"]` ha 2 voci; `fields["Priorità"] == "Must"` (commento tolto); `NFR-0004.fields["Misura"]` comincia con `95° percentile`; `status == "approvato"`.
  - `test_id_variants`: `### REQ-12 — X` e `### req-0012 - X` → nessun requisito e un `ID_FORMAT` ciascuno; `### REQ-0013 – X` (lineetta corta) → riconosciuto; un `NFR-0001` sotto `Requisiti funzionali` → `ID_FORMAT`.
  - `test_crlf_and_bom`: lo stesso documento con BOM e `\r\n` → stessi requisiti, campi e problemi del documento pulito.
  - `test_validate_ok`: documento completo dell'esempio → `[]`.
  - `test_validate_problems`: senza `Glossario` → `SECTION_MISSING`; `Vincoli` prima di `Scenari` → `SECTION_ORDER`; due `REQ-0012` → `ID_DUPLICATE`; REQ con `Criteri di accettazione: vedi sotto` e nessuna voce → `NO_ACCEPTANCE_CRITERIA`; NFR con `Misura: veloce` → `NFR_NOT_MEASURABLE`; NFR con `Misura: 300` → `NFR_NOT_MEASURABLE`; NFR senza `Come si verifica` → `NFR_NO_VERIFICATION`; REQ `rimosso` senza criteri → nessun rilievo.
  - `test_next_id_skips_handwritten`: contatore vuoto, documento con `REQ-0007` → `next_requirement_id(root, "REQ") == "REQ-0008"`; seconda chiamata → `"REQ-0009"`; prefisso `"ADR"` e `"../REQ"` → `AvtError` `ARGS_INVALID` e nessun file scritto.
  - `test_cli_req_doc`: `req-doc.py validate .team-memory/progetto/requisiti/requisiti.md` (percorso relativo alla radice) → uscita 0; file assente → uscita 1 `REQUIREMENTS_NOT_FOUND`; file da `MAX_INPUT_BYTES + 1` byte → uscita 1 `INPUT_TOO_LARGE`.
  - `test_journal_uses_requirements_parser`: `summary-check` su un riepilogo che cita `REQ-0012`, definito nella forma di 00 §4.2 dentro `requisiti.md` → nessun `BROKEN_LINK`; un `REQ-0099` non definito → `BROKEN_LINK`.
- [ ] **Step 2: Verifica che falliscono.** Run: `python -m pytest plugins/agentic-virtual-team/tests/test_requirements.py plugins/agentic-virtual-team/tests/test_reqcheck.py -v` → FAIL (`ImportError`).
- [ ] **Step 3: Implementa** `requirements.py` (H1), `reqcheck.validate` (H2), `reqcheck.next_requirement_id` (H3: legge `requisiti.md` se esiste, porta il contatore oltre il massimo sotto il lock usato da `ids.next_id`), i due script, e in `journal.py` sostituisci la lettura dei titoli con `requirements.defined_ids` su `requisiti.md` e su `versioni/*.md` (un file illeggibile si salta come prima).
- [ ] **Step 4: Aggiorna.** `requirements-elicitation/SKILL.md`: codici di `req-doc.py` (anche `SECTION_ORDER`), `req-id.py next` è un comando che scrive il contatore e non collide con gli ID scritti a mano. `template-requisiti.md`: campo facoltativo `- **Interfaccia:** API <!-- API | UI | nessuna -->` nel requisito funzionale e la regola "i termini di dominio si scrivono in corsivo e stanno nel Glossario". Togli i due script da `pending-scripts.yaml`; test di contratto: `["validate", "r.md"]` e `["next", "BAD"]` (dà `ARGS_INVALID` senza scrivere).
- [ ] **Step 5: Verifica.** Run: `python -m pytest plugins/agentic-virtual-team/tests -q` → PASS.
- [ ] **Step 6: Commit.** `feat(requirements-elicitation): requirements parser, req-doc.py and req-id.py`

---

### Task 2: `req-diff.py`

**Files:**
- Create: `skills/requirements-elicitation/scripts/req-diff.py`
- Modify: `lib/avt/reqcheck.py`, `skills/requirements-elicitation/SKILL.md`, `tests/pending-scripts.yaml`, `tests/test_contract_all_scripts.py`
- Test: `tests/test_reqcheck.py`

**Interfaces:**
- Consumes: `requirements.load`, `Requirement.fields/items/title/active` (Task 1).
- Produces: `reqcheck.resolve_version(root: Path, arg: str) -> str` (H4); `reqcheck.diff(old: Document, new: Document) -> dict` (`{"added", "removed", "modified"}`); CLI `req-diff.py <A> <B>` → `pass`, extra il dizionario.

- [ ] **Step 1: Test che falliscono:**
  - `test_diff_added_removed_modified`: v1 con REQ-0001, REQ-0002, NFR-0001; v2 senza REQ-0002, con REQ-0003, REQ-0001 con un criterio in più, NFR-0001 con `Misura` cambiata → `added == ["REQ-0003"]`, `removed == ["REQ-0002"]`, `modified == [{"id": "NFR-0001", "fields": ["Misura"]}, {"id": "REQ-0001", "fields": ["Criteri di accettazione"]}]` (ordine per ID).
  - `test_diff_status_rimosso_counts_as_removed`: REQ-0002 presente in v2 con `Stato: rimosso` → in `removed`, non in `modified`.
  - `test_diff_title_change`: titolo cambiato → `fields == ["titolo"]`.
  - `test_cli_versions`: `.team-memory/progetto/requisiti/versioni/v1.md` e `requisiti.md`; `req-diff.py 1 corrente` → uscita 0; `req-diff.py 1 7` con `v7` assente → uscita 1 `REQUIREMENTS_NOT_FOUND`.
- [ ] **Step 2: Verifica che falliscono.** Run: `python -m pytest plugins/agentic-virtual-team/tests/test_reqcheck.py -v -k diff` → FAIL.
- [ ] **Step 3: Implementa** `resolve_version`, `diff` e lo script. Due campi sono uguali se il testo, con spazi compressi, coincide; le voci si confrontano come liste.
- [ ] **Step 4: Aggiorna** `SKILL.md` (forme degli argomenti `N`, `corrente`, percorso); via la frase sul piano 1C-3 da `requirements-elicitation/SKILL.md`; togli lo script da `pending-scripts.yaml`; test di contratto: `["r1.md", "r2.md"]`.
- [ ] **Step 5: Verifica.** Run: `python -m pytest plugins/agentic-virtual-team/tests -q` → PASS.
- [ ] **Step 6: Commit.** `feat(requirements-elicitation): req-diff.py compares requirement versions`

---

### Task 3: `req-lint.py`

**Files:**
- Create: `skills/requirements-quality/scripts/req-lint.py`
- Modify: `lib/avt/reqcheck.py`, `skills/requirements-quality/SKILL.md`, `tests/pending-scripts.yaml`, `tests/test_contract_all_scripts.py`
- Test: `tests/test_reqcheck.py`

**Interfaces:**
- Consumes: `requirements.load`, `requirements.section_text` (Task 1); `config.load_parameters(...)["requirements.ambiguous_lexicon"]`.
- Produces: `reqcheck.WEAK_VERBS`, `reqcheck.TBD_MARKERS = ("TBD", "TODO", "da definire", "???", "XXX")`, `reqcheck.lint(doc: Document, lexicon: list[str]) -> list[Detail]` (H5); CLI `req-lint.py <file>`.

- [ ] **Step 1: Test che falliscono:**
  - `test_lint_codes`: `Descrizione: L'esportazione deve essere veloce` → `AMBIGUOUS_TERM` con `where` `<file>:<riga>`; `Descrizione: Il sistema dovrebbe esportare` → `WEAK_VERB` e **non** `AMBIGUOUS_TERM` (anche se "dovrebbe" è nel lessico); `Misura: TBD` → solo `TBD_FOUND`; `Misura: entro 300` → `NUMBER_WITHOUT_UNIT`; `Misura: 95° percentile ≤ 300 ms` → nessun rilievo.
  - `test_lint_ignores_priority_and_comments` (Review Focus 2): `Priorità: Should <!-- Must | Should | Could | Won't -->` e `Stato: bozza <!-- bozza | da chiarire | approvato | rimosso -->` → nessun rilievo.
  - `test_lint_word_boundaries`: "sicurezza" non segnala "sicuro"; "accesso sicuro" sì; "app veloce" nella sezione `Fuori ambito` → nessun rilievo.
  - `test_lint_ids_and_dates_not_numbers`: `Descrizione: come REQ-0012, entro il 17/10/2026` → nessun `NUMBER_WITHOUT_UNIT`.
  - `test_lint_custom_lexicon`: `calibrazione/parametri.yaml` del progetto con `requirements.ambiguous_lexicon` = `["zippy"]` (formato dei profili come in `test_relevance_rules`) → "zippy" segnalato, "veloce" no.
  - `test_cli_lint`: documento pulito → uscita 0; con un rilievo → uscita 1.
- [ ] **Step 2: Verifica che falliscono.** Run: `python -m pytest plugins/agentic-virtual-team/tests/test_reqcheck.py -v -k lint` → FAIL.
- [ ] **Step 3: Implementa** `lint` e lo script (regex compilate una volta per lessico; per ogni parola trovata un solo codice, nell'ordine `TBD_FOUND`, `WEAK_VERB`, `AMBIGUOUS_TERM`).
- [ ] **Step 4: Aggiorna** `requirements-quality/SKILL.md` (campi controllati ed esclusi, codici, lessico da `requirements.ambiguous_lexicon`); togli lo script da `pending-scripts.yaml`; test di contratto: `["r.md"]`.
- [ ] **Step 5: Verifica.** Run: `python -m pytest plugins/agentic-virtual-team/tests -q` → PASS.
- [ ] **Step 6: Commit.** `feat(requirements-quality): req-lint.py finds ambiguous, weak and unmeasured wording`

---

### Task 4: `req-coverage.py` e `req-refs.py`

**Files:**
- Create: `skills/requirements-quality/scripts/req-coverage.py`, `skills/requirements-quality/scripts/req-refs.py`
- Modify: `lib/avt/reqcheck.py`, `skills/requirements-quality/SKILL.md`, `tests/pending-scripts.yaml`, `tests/test_contract_all_scripts.py`
- Test: `tests/test_reqcheck.py`

**Interfaces:**
- Consumes: `requirements.load`, `requirements.defined_ids`, `Document.glossary` (Task 1).
- Produces: `reqcheck.BASE_CATEGORIES`, `reqcheck.TAG_CATEGORIES` (H6); `reqcheck.coverage(doc: Document, tags: list[str]) -> tuple[dict, list[Detail]]`; `reqcheck.refs(doc: Document) -> list[Detail]` (H7); CLI `req-coverage.py <file> [--tags a,b]`, `req-refs.py <file>`.

- [ ] **Step 1: Test che falliscono:**
  - `test_coverage_base`: NFR di `prestazioni`, `sicurezza`, `disponibilità`, `usabilità`, `manutenibilità` → `pass`; senza `usabilità` → un `NFR_CATEGORY_MISSING` con `where == "usabilità"`.
  - `test_coverage_tags`: `--tags pii` senza NFR di `privacy` e `conformità` → due rilievi; un NFR `rimosso` di `privacy` non copre; `Categoria: Privacy` (maiuscola) copre.
  - `test_coverage_unknown_tag`: `--tags blockchain` → uscita 2 `ARGS_INVALID`.
  - `test_refs_ids`: Descrizione che cita `REQ-0099` non definito → `UNDEFINED_ID`; cita `REQ-0001` definito (anche `rimosso`) → niente.
  - `test_refs_terms`: Glossario con `- **Ordine:** ...` e tabella `| Cliente | ... |`; testo con `*ordine*` e `_cliente_` → niente; `*fattura*` → `UNDEFINED_TERM`; le etichette in grassetto `**Attori:**` → niente.
- [ ] **Step 2: Verifica che falliscono.** Run: `python -m pytest plugins/agentic-virtual-team/tests/test_reqcheck.py -v -k "coverage or refs"` → FAIL.
- [ ] **Step 3: Implementa** `coverage`, `refs` e i due script (corsivo: `(?<![*\w])\*(?!\*)([^*\n]+?)\*(?![*\w])` oppure `(?<![_\w])_([^_\n]+?)_(?![_\w])`).
- [ ] **Step 4: Aggiorna** `SKILL.md` (categorie di base e per tag, convenzione del corsivo); togli i due script da `pending-scripts.yaml`; test di contratto: `["r.md"]` per entrambi.
- [ ] **Step 5: Verifica.** Run: `python -m pytest plugins/agentic-virtual-team/tests -q` → PASS.
- [ ] **Step 6: Commit.** `feat(requirements-quality): req-coverage.py and req-refs.py`

---

### Task 5: `req-dup.py`

**Files:**
- Create: `skills/requirements-quality/scripts/req-dup.py`
- Modify: `lib/avt/reqcheck.py`, `lib/avt/lessons.py` (`jaccard` pubblica, usata da `dedupe`), `lib/avt/defaults.py` (`requirements.duplicate_threshold: 0.80`), `skills/requirements-quality/SKILL.md`, `tests/pending-scripts.yaml`, `tests/test_contract_all_scripts.py`
- Test: `tests/test_reqcheck.py`, `tests/test_lessons.py`

**Interfaces:**
- Consumes: `requirements.load` (Task 1); `lessons._WORD`.
- Produces: `lessons.jaccard(a: set[str], b: set[str]) -> float` (0.0 se entrambi vuoti); `reqcheck.duplicates(doc: Document, threshold: float) -> list[Detail]` (H8); CLI `req-dup.py <file> [--threshold X]`.

- [ ] **Step 1: Test che falliscono:**
  - `test_dup_pair`: REQ-0001 e REQ-0002 con titolo e descrizione quasi uguali (una parola diversa su dieci) → un `NEAR_DUPLICATE` con `where == "REQ-0001,REQ-0002"`; un REQ e un NFR simili non si confrontano; un REQ `rimosso` non si confronta.
  - `test_dup_threshold`: con `--threshold 0.99` → `pass`; `--threshold 0` e `--threshold 1.5` → uscita 2 `ARGS_INVALID`.
  - `test_dup_default_from_parameters`: senza `--threshold` vale `0.80` (una coppia a 0.85 è segnalata, una a 0.75 no).
  - `test_jaccard_public`: `lessons.jaccard({"a"}, {"a", "b"}) == 0.5`; `lessons.jaccard(set(), set()) == 0.0`; i test esistenti di `dedupe` restano verdi.
- [ ] **Step 2: Verifica che falliscono.** Run: `python -m pytest plugins/agentic-virtual-team/tests/test_reqcheck.py plugins/agentic-virtual-team/tests/test_lessons.py -v -k "dup or jaccard"` → FAIL.
- [ ] **Step 3: Implementa** `lessons.jaccard` (e `dedupe` che la usa), `duplicates` e lo script; aggiungi il parametro ai default.
- [ ] **Step 4: Aggiorna** `SKILL.md` (soglia e parametro); via la frase sul piano 1C-3 da `requirements-quality/SKILL.md`; togli lo script da `pending-scripts.yaml`; test di contratto: `["r.md"]`.
- [ ] **Step 5: Verifica.** Run: `python -m pytest plugins/agentic-virtual-team/tests -q` → PASS.
- [ ] **Step 6: Commit.** `feat(requirements-quality): req-dup.py finds near-duplicate requirements`

---

### Task 6: Modello dell'architettura e `arch-model-validate.py`

**Files:**
- Create: `lib/avt/archmodel.py`, `skills/architecture-design/scripts/arch-model-validate.py`
- Modify: `skills/architecture-design/SKILL.md`, `tests/pending-scripts.yaml`, `tests/test_contract_all_scripts.py`
- Test: `tests/test_archmodel.py`

**Interfaces:**
- Consumes: `requirements.MAX_INPUT_BYTES` (Task 1).
- Produces: `@dataclass Element(alias: str, kind: str, label: str, external: bool, parent: str | None, tags: list[str], requirements: list[str], line: int)`; `@dataclass Model(format: str, elements: dict[str, Element], relations: list[tuple[str, str, int]], problems: list[Detail])`; `archmodel.parse_text(text: str, fmt: str, where: str) -> Model` (`fmt` ∈ `mermaid|structurizr`); `archmodel.load(root: Path, arg: str) -> Model` (`MODEL_NOT_FOUND`, `INPUT_TOO_LARGE`; estensione diversa da `.mmd`/`.dsl` → modello vuoto con un problema `PARSE_ERROR`); `archmodel.check(model: Model) -> list[Detail]` (H10: problemi di lettura + `ELEMENT_UNDEFINED` + `ELEMENT_DUPLICATE`); CLI `arch-model-validate.py <modello>`.

- [ ] **Step 1: Test che falliscono:**
  - `test_mermaid_c4`: `C4Container` con `Person(admin, "Amministratore")`, `System_Boundary(s, "Ordini") { Container(api, "API", "FastAPI", "Ordini ed export REQ-0012", $tags="pii,hot_path") ContainerDb(db, "DB", "PostgreSQL") }` (su più righe), `System_Ext(mail, "Posta")`, `Rel(admin, api, "usa")`, `Rel(api, db, "legge")` → 5 elementi (`s` di tipo `system`), `api.parent == "s"`, `api.tags == ["pii", "hot_path"]`, `api.requirements == ["REQ-0012"]`, `mail.external is True`, 2 relazioni, nessun problema.
  - `test_structurizr`: `workspace { model { u = person "Utente" ; s = softwareSystem "Ordini" { api = container "API" "Export REQ-0012" "FastAPI" { tags "pii" } } ; u -> api "usa" } views { systemContext s { include * } } }` (su più righe) → `api.kind == "container"`, `api.parent == "s"`, `api.tags == ["pii"]`, 1 relazione; il blocco `views` non produce elementi.
  - `test_problems`: `Rel(admin, ghost, "x")` → `ELEMENT_UNDEFINED` con `where` = riga; due `Container(api, ...)` → `ELEMENT_DUPLICATE`; parentesi non chiusa → `PARSE_ERROR` con riga; file senza intestazione C4 → `PARSE_ERROR`; DSL con `}` in più → `PARSE_ERROR`; commenti `%%`, `//`, `/* */` e righe `UpdateElementStyle(...)` ignorati.
  - `test_deep_nesting`: 2000 confini annidati → nessun `RecursionError` (esito `pass` o `PARSE_ERROR`, mai traceback).
  - `test_cli_validate`: modello valido → uscita 0 con extra `format == "mermaid"`, `elements`, `relations`; `modello.txt` → uscita 1 `PARSE_ERROR`; file assente → uscita 1 `MODEL_NOT_FOUND`.
- [ ] **Step 2: Verifica che falliscono.** Run: `python -m pytest plugins/agentic-virtual-team/tests/test_archmodel.py -v` → FAIL.
- [ ] **Step 3: Implementa** `archmodel.py` (H9): un tokenizzatore lineare per stringhe, parentesi e graffe condiviso dai due formati, poi una tabella delle parole chiave per formato; uno stack esplicito dei blocchi dà `parent` (nessuna ricorsione sulla profondità del file).
- [ ] **Step 4: Aggiorna** `architecture-design/SKILL.md` §5-6: dove scrivere gli ID dei requisiti nell'elemento (H9), come si scrivono i tag nei due formati, codici; togli lo script da `pending-scripts.yaml`; test di contratto: `["modello.mmd"]`.
- [ ] **Step 5: Verifica.** Run: `python -m pytest plugins/agentic-virtual-team/tests -q` → PASS.
- [ ] **Step 6: Commit.** `feat(architecture-design): C4 model parser and arch-model-validate.py`

---

### Task 7: `trace-matrix.py`

**Files:**
- Create: `skills/architecture-design/scripts/trace-matrix.py`
- Modify: `lib/avt/archmodel.py`, `skills/architecture-design/SKILL.md`, `tests/pending-scripts.yaml`, `tests/test_contract_all_scripts.py`
- Test: `tests/test_archmodel.py`

**Interfaces:**
- Consumes: `requirements.load`, `Requirement.active` (Task 1); `archmodel.load`, `archmodel.check`, `Element` (Task 6).
- Produces: `archmodel.components(model: Model) -> list[Element]`; `archmodel.trace(doc: Document, model: Model) -> tuple[dict, list[Detail]]` (H10); CLI `trace-matrix.py --requirements R --model M` → extra `{"matrix", "uncovered", "orphans"}`.

- [ ] **Step 1: Test che falliscono:**
  - `test_trace_ok`: REQ-0012 e NFR-0004 citati da `api` e `db` → `pass`, `matrix == {"NFR-0004": ["db"], "REQ-0012": ["api"]}`.
  - `test_trace_uncovered_and_orphan`: REQ-0013 non citato → `REQ_UNCOVERED`; container `cache` senza ID → `COMPONENT_ORPHAN`; una `Person` e un `System_Ext` senza ID non sono orfani; REQ-0014 `rimosso` non citato → niente.
  - `test_trace_parent_not_orphan`: `Container_Boundary(api, ...)` senza ID che contiene `Component(export, ..., "REQ-0012")` → `api` non è orfano.
  - `test_trace_context_only`: modello `C4Context` con solo `System(s, "Ordini", "REQ-0012")` e una `Person` → i componenti sono i sistemi, `pass`.
  - `test_trace_model_with_parse_errors`: modello con `PARSE_ERROR` → uscita 1 con il `PARSE_ERROR` tra i dettagli e `matrix == {}`.
- [ ] **Step 2: Verifica che falliscono.** Run: `python -m pytest plugins/agentic-virtual-team/tests/test_archmodel.py -v -k trace` → FAIL.
- [ ] **Step 3: Implementa** `components`, `trace` e lo script.
- [ ] **Step 4: Aggiorna** `SKILL.md` §8 (che cosa conta come componente; persone e sistemi esterni esclusi); togli lo script da `pending-scripts.yaml`; test di contratto: `["--requirements", "r.md", "--model", "m.mmd"]`.
- [ ] **Step 5: Verifica.** Run: `python -m pytest plugins/agentic-virtual-team/tests -q` → PASS.
- [ ] **Step 6: Commit.** `feat(architecture-design): trace-matrix.py links requirements and components`

---

### Task 8: `adr.py`

**Files:**
- Create: `lib/avt/adr.py`, `skills/architecture-design/scripts/adr.py`
- Modify: `lib/avt/entries.py` (solo se servono i campi facoltativi `supersedes`/`superseded_by` per `adr`), `skills/architecture-design/SKILL.md`, `skills/architecture-design/references/adr-template.md`, `tests/pending-scripts.yaml`, `tests/test_contract_all_scripts.py`
- Test: `tests/test_adr.py`

**Interfaces:**
- Consumes: `ids.next_id`, `ids.ID_PATTERN`, `entries.read_entry`, `entries.write_entry`, `entries.validate_entry`, `locking.file_lock`, `paths.area_path(root, "adr", create=True)`, `clock.now`.
- Produces: `adr.check_id(value: str) -> str` (`ARGS_INVALID` se non `ADR-\d{4,}`); `adr.new(root: Path, title: str, requirements: list[str]) -> str`; `adr.list_adrs(root: Path) -> tuple[list[dict], list[Detail]]`; `adr.supersede(root: Path, old: str, new: str) -> None` (H11); CLI `adr.py new --title T [--requirements ID,ID]` (extra `{"id", "path"}`), `adr.py list` (extra `{"adrs"}`), `adr.py supersede ADR-n --by ADR-m`.

- [ ] **Step 1: Test che falliscono:**
  - `test_new_adr`: `new --title "Monolite modulare" --requirements REQ-0014,NFR-0004` → `ADR-0001.md` con `status: proposed`, `author: ArchitectureModeling`, `requirements: [REQ-0014, NFR-0004]`, `created` = `AVT_NOW`, corpo con `# ADR-0001 — Monolite modulare` e le 4 sezioni nell'ordine; la voce passa `entries.validate_entry`.
  - `test_new_invalid`: `--title ""` → `ARGS_INVALID`; `--requirements REQ-12` → `ARGS_INVALID`; nessun file scritto e nessun ID consumato.
  - `test_list`: tre ADR (uno illeggibile) → due voci in ordine di ID e un `ADR_UNREADABLE` (`warning`), stato `pass`.
  - `test_supersede`: ADR-0001 `active`, ADR-0002 `proposed` → dopo `supersede ADR-0001 --by ADR-0002`: 0001 `superseded` con `superseded_by: ADR-0002`, 0002 con `supersedes: [ADR-0001]` e ancora `proposed`.
  - `test_supersede_rules`: ADR-0003 inesistente → `ADR_NOT_FOUND`; `--by` un ADR `active` → `ADR_ACTIVE_IMMUTABLE`; vecchio già `superseded` → `ADR_ALREADY_SUPERSEDED`; `ADR-0001 --by ADR-0001` → `ARGS_INVALID`; in ogni caso nessun file cambiato (confronto del contenuto prima e dopo).
  - `test_supersede_path_traversal` (Review Focus 5): `supersede ../../x --by ADR-0002` e `supersede ADR-0001 --by ADR-0002/../../y` → uscita 2 `ARGS_INVALID`, nessun file letto o scritto fuori da `progetto/adr/` (spia su `Path.read_text` e `Path.write_text`).
- [ ] **Step 2: Verifica che falliscono.** Run: `python -m pytest plugins/agentic-virtual-team/tests/test_adr.py -v` → FAIL.
- [ ] **Step 3: Implementa** `lib/avt/adr.py` e lo script (controllo degli ID prima di ogni percorso; in `new` il controllo degli argomenti prima di `next_id`; le due scritture di `supersede` sotto un solo `file_lock` sulla cartella `adr`, con controllo di entrambi i file prima di scrivere il primo).
- [ ] **Step 4: Aggiorna** `SKILL.md` §7 e `adr-template.md` (regola 3 con `ADR_ALREADY_SUPERSEDED`; campi `supersedes`/`superseded_by`; titolo nel corpo); togli lo script da `pending-scripts.yaml`; test di contratto: `["list"]`.
- [ ] **Step 5: Verifica.** Run: `python -m pytest plugins/agentic-virtual-team/tests -q` → PASS.
- [ ] **Step 6: Commit.** `feat(architecture-design): adr.py new, list and supersede`

---

### Task 9: `options-score.py`

**Files:**
- Create: `lib/avt/options.py`, `skills/architecture-design/scripts/options-score.py`
- Modify: `skills/architecture-design/SKILL.md`, `skills/architecture-design/references/scheda-alternativa.md` (formato di `pesi.yaml`; via la frase "se lo script indica un formato diverso"), `tests/pending-scripts.yaml`, `tests/test_contract_all_scripts.py`
- Test: `tests/test_options.py`

**Interfaces:**
- Consumes: `requirements.MAX_INPUT_BYTES` (Task 1).
- Produces: `options.MAX_NODES = 200_000`; `options.count_nodes(data, limit: int) -> int` (visita iterativa, ogni oggetto contato una volta per `id()`, si ferma oltre `limit`); `options.load_yaml(root: Path, arg: str) -> dict` (`INPUT_NOT_FOUND`, `INPUT_TOO_LARGE`; YAML non valido o radice non mappa → `fail` `INPUT_INVALID`); `options.score(options: dict, weights: dict) -> tuple[dict, list[Detail]]` (H12; il dizionario è `{"scores", "best"}`); CLI `options-score.py --options F --weights G`.

- [ ] **Step 1: Test che falliscono:**
  - `test_score_example`: le alternative A e B dell'esempio di `scheda-alternativa.md` con pesi `NFR-0004: 0.6`, `NFR-0007: 0.4` → A `3.6`, B `3.8`, `best == ["B"]`, `contributions` di B `{"NFR-0004": 1.8, "NFR-0007": 2.0}`, ordine `[B, A]`.
  - `test_score_tie`: punteggi uguali → `best == ["A", "B"]`.
  - `test_score_problems`: pesi `0.6 + 0.5` → `WEIGHTS_NOT_NORMALIZED`; peso `-0.1` → `WEIGHTS_NOT_NORMALIZED`; `reason: ""` → `RATING_WITHOUT_REASON`; `value: 6` e `value: 3.5` → `RATING_INVALID`; criterio pesato assente da B → `RATING_MISSING`; in tutti i casi `fail` e `scores == []`.
  - `test_score_unweighted_warning`: valutazione su `NFR-0099` non pesato → `RATING_UNWEIGHTED` (`warning`), stato `pass`.
  - `test_cli_inputs`: `--options` assente → uscita 1 `INPUT_NOT_FOUND`; file con `- a` (lista) → uscita 1 `INPUT_INVALID`; YAML con alias a cascata → uscita 1 `INPUT_TOO_LARGE`.
- [ ] **Step 2: Verifica che falliscono.** Run: `python -m pytest plugins/agentic-virtual-team/tests/test_options.py -v` → FAIL.
- [ ] **Step 3: Implementa** `options.py` e lo script.
- [ ] **Step 4: Aggiorna** `SKILL.md` §4 e `scheda-alternativa.md` (formato definitivo dei due file, codici); via la frase sul piano 1C-3 da `architecture-design/SKILL.md`; togli lo script da `pending-scripts.yaml`; test di contratto: `["--options", "a.yaml", "--weights", "p.yaml"]`.
- [ ] **Step 5: Verifica.** Run: `python -m pytest plugins/agentic-virtual-team/tests -q` → PASS.
- [ ] **Step 6: Commit.** `feat(architecture-design): options-score.py weighted comparison`

---

### Task 10: Contratti OpenAPI e `openapi-lint.py`

**Files:**
- Create: `lib/avt/openapi.py`, `skills/api-design/scripts/openapi-lint.py`
- Modify: `tests/reqfactory.py` (`make_openapi`), `skills/api-design/SKILL.md`, `tests/pending-scripts.yaml`, `tests/test_contract_all_scripts.py`
- Test: `tests/test_openapi.py`

**Interfaces:**
- Consumes: `requirements.MAX_INPUT_BYTES` (Task 1); `options.count_nodes`, `options.MAX_NODES` (Task 9).
- Produces: `openapi.load(root: Path, arg: str) -> dict` (`CONTRACT_NOT_FOUND`, `INPUT_TOO_LARGE`, `CONTRACT_INVALID`, `CONTRACT_FORMAT_UNSUPPORTED` con `status="not_run"`); `openapi.resolve(doc: dict, node, depth: int = 10)` (H13); `openapi.operations(doc: dict) -> list[tuple[str, str, dict]]` (`(METHOD, path, operazione)`, metodi `get put post delete patch head options trace`); `openapi.lint_internal(doc: dict) -> list[Detail]`; `openapi.run_tool(argv: list[str]) -> str` (unico punto che lancia un processo, sostituibile nei test; tempo scaduto o uscita illeggibile → `AvtError` `TOOL_FAILED` con `status="error"`); `openapi.spectral_details(json_text: str) -> list[Detail]`; CLI `openapi-lint.py <contratto> [--engine auto|internal|spectral]` → extra `{"engine"}`.

- [ ] **Step 1: Test che falliscono:**
  - `test_lint_clean`: contratto 3.0.3 con `GET /ordini/{id}` (parametro `id` `in: path` `required: true`, `operationId`, `summary`, risposta `200` con `example`) → `pass`, nessun dettaglio.
  - `test_lint_errors`: `openapi: 2.0` → `LINT_ERROR`; senza `info.version` → `LINT_ERROR`; operazione senza `responses` → `LINT_ERROR`; due `operationId` uguali → `LINT_ERROR`; `{id}` non dichiarato → `LINT_ERROR`; `$ref: '#/components/schemas/Manca'` → `LINT_ERROR`; senza `operationId` → `LINT_WARNING`; `$ref: 'https://x/schema.yaml'` → `LINT_WARNING` e nessuna richiesta di rete (spia su `urllib.request.urlopen` e `socket.socket`).
  - `test_example_missing`: risposta `201` con schema senza esempi → `EXAMPLE_MISSING`, stato `fail`; risposta `404` senza esempi → niente.
  - `test_hostile_contracts` (Review Focus 3): `$ref` circolare `A → B → A` → termina in meno di 2 s senza `RecursionError`; YAML con 10 alias annidati che moltiplicano per 10 → `INPUT_TOO_LARGE`; file da 6 MB → `INPUT_TOO_LARGE` senza leggerlo.
  - `test_spectral_adapter`: `shutil.which("spectral")` simulato e `run_tool` sostituito che restituisce `[{"code": "operation-tags", "severity": 1, "path": ["paths", "/a", "get"], "message": "m"}, {"code": "x", "severity": 0, "path": [], "message": "e"}]` → `engine == "spectral"`, un `LINT_WARNING` con `where == "paths./a.get"` e un `LINT_ERROR`; JSON illeggibile → uscita 2 `TOOL_FAILED`.
  - `test_engine_selection`: senza `spectral` sul `PATH`, `--engine auto` → `engine == "internal"`; `--engine spectral` → uscita 3 `not_run`.
  - `test_asyncapi`: file con `asyncapi: 2.6.0` → uscita 3 `CONTRACT_FORMAT_UNSUPPORTED`.
- [ ] **Step 2: Verifica che falliscono.** Run: `python -m pytest plugins/agentic-virtual-team/tests/test_openapi.py -v` → FAIL.
- [ ] **Step 3: Implementa** `openapi.py` (prima della lettura il controllo della dimensione; dopo `safe_load` il conteggio dei nodi con l'insieme degli `id()` già visti, oltre `MAX_NODES` → `INPUT_TOO_LARGE`) e lo script.
- [ ] **Step 4: Aggiorna** `api-design/SKILL.md` (motori, regole interne, codici, `TOOL_FAILED`, `CONTRACT_FORMAT_UNSUPPORTED`); togli lo script da `pending-scripts.yaml`; test di contratto: `["c.yaml"]`.
- [ ] **Step 5: Verifica.** Run: `python -m pytest plugins/agentic-virtual-team/tests -q` → PASS.
- [ ] **Step 6: Commit.** `feat(api-design): OpenAPI reader and openapi-lint.py`

---

### Task 11: `api-breaking.py`

**Files:**
- Create: `skills/api-design/scripts/api-breaking.py`
- Modify: `lib/avt/openapi.py`, `skills/api-design/SKILL.md`, `tests/pending-scripts.yaml`, `tests/test_contract_all_scripts.py`
- Test: `tests/test_openapi.py`

**Interfaces:**
- Consumes: `openapi.load`, `openapi.resolve`, `openapi.operations`, `openapi.run_tool` (Task 10).
- Produces: `openapi.breaking_internal(old: dict, new: dict) -> list[dict]` (voci `{"rule", "method", "path", "detail"}`, H14); `openapi.oasdiff_changes(json_text: str) -> list[dict]`; CLI `api-breaking.py <vecchio> <nuovo> [--engine auto|internal|oasdiff]` → extra `{"engine", "changes"}`.

- [ ] **Step 1: Test che falliscono** (contratti da `make_openapi`):
  - `test_breaking_rules`: un caso per regola di H14 — percorso tolto (`PATH_REMOVED`), `DELETE` tolto da un percorso che resta (`OPERATION_REMOVED`), parametro `limit` nuovo `required: true` (`PARAM_REQUIRED_ADDED`), parametro facoltativo diventato obbligatorio (`PARAM_REQUIRED_ADDED`), `requestBody.required` da `false` a `true` (`REQUEST_BODY_REQUIRED`), proprietà `note` aggiunta a `required` nello schema della richiesta via `$ref` (`REQUEST_PROPERTY_REQUIRED_ADDED`), risposta `200` tolta (`RESPONSE_REMOVED`), proprietà `total` tolta dalla risposta `200` (`RESPONSE_PROPERTY_REMOVED`), `type: integer` → `type: string` (`TYPE_CHANGED`); ognuno → `BREAKING_CHANGE` con `where == "<METHOD> <path>"`, stato `fail`.
  - `test_compatible_changes`: nuovo endpoint, nuovo parametro facoltativo, nuova proprietà facoltativa nella risposta, nuovo codice `4xx` → `pass`, `changes == []`.
  - `test_breaking_cyclic_refs`: schemi circolari nei due contratti → termina senza `RecursionError`.
  - `test_oasdiff_adapter`: `run_tool` sostituito con un JSON di due voci (una `ERR`, una `WARN`) → una modifica, `engine == "oasdiff"`; `--engine oasdiff` senza lo strumento → uscita 3.
- [ ] **Step 2: Verifica che falliscono.** Run: `python -m pytest plugins/agentic-virtual-team/tests/test_openapi.py -v -k breaking` → FAIL.
- [ ] **Step 3: Implementa** `breaking_internal`, `oasdiff_changes` e lo script.
- [ ] **Step 4: Aggiorna** `SKILL.md` (regole interne, motore oasdiff); togli lo script da `pending-scripts.yaml`; test di contratto: `["v1.yaml", "v2.yaml"]`.
- [ ] **Step 5: Verifica.** Run: `python -m pytest plugins/agentic-virtual-team/tests -q` → PASS.
- [ ] **Step 6: Commit.** `feat(api-design): api-breaking.py finds incompatible contract changes`

---

### Task 12: `api-trace.py`

**Files:**
- Create: `skills/api-design/scripts/api-trace.py`
- Modify: `lib/avt/openapi.py`, `skills/api-design/SKILL.md`, `tests/pending-scripts.yaml`, `tests/test_contract_all_scripts.py`
- Test: `tests/test_openapi.py`

**Interfaces:**
- Consumes: `openapi.load`, `openapi.operations` (Task 10); `requirements.load`, `requirements.defined_ids`, `Requirement.fields`, `Requirement.active` (Task 1).
- Produces: `openapi.trace(doc: dict, reqs: Document) -> tuple[list[dict], list[Detail]]` (H10); CLI `api-trace.py --contract C --requirements R` → extra `{"endpoints"}`.

- [ ] **Step 1: Test che falliscono:**
  - `test_trace_ok`: `GET /ordini/export` con `x-requirements: [REQ-0012]`, `POST /ordini` con `description: "Crea un ordine (REQ-0010)"`, REQ-0010 e REQ-0012 con `Interfaccia: API` → `pass`, `endpoints` con i due ID.
  - `test_trace_missing`: operazione senza ID → `ENDPOINT_WITHOUT_REQ`; REQ-0013 `Interfaccia: API` non citato → `REQ_WITHOUT_ENDPOINT`; REQ-0014 `Interfaccia: UI` o senza campo → niente; REQ-0015 `rimosso` con `Interfaccia: API` → niente.
  - `test_trace_undefined_id`: operazione con `x-requirements: [REQ-0099]` → `UNDEFINED_ID` (`warning`) e l'operazione conta come collegata.
- [ ] **Step 2: Verifica che falliscono.** Run: `python -m pytest plugins/agentic-virtual-team/tests/test_openapi.py -v -k trace` → FAIL.
- [ ] **Step 3: Implementa** `trace` e lo script.
- [ ] **Step 4: Aggiorna** `SKILL.md` ("Collegamento ai requisiti": `x-requirements` o ID nella descrizione; campo `Interfaccia`); via la frase sul piano 1C-3 da `api-design/SKILL.md`; togli lo script da `pending-scripts.yaml`; test di contratto: `["--contract", "c.yaml", "--requirements", "r.md"]`.
- [ ] **Step 5: Verifica.** Run: `python -m pytest plugins/agentic-virtual-team/tests -q` → PASS.
- [ ] **Step 6: Commit.** `feat(api-design): api-trace.py links endpoints and requirements`

---

### Task 13: `wave-validate.py`

**Files:**
- Create: `lib/avt/waveplan.py`, `skills/wave-planning/scripts/wave-validate.py`
- Modify: `tests/reqfactory.py` (`make_wave`), `skills/wave-planning/SKILL.md`, `tests/pending-scripts.yaml`, `tests/test_contract_all_scripts.py`
- Test: `tests/test_waveplan.py`

**Interfaces:**
- Consumes: `waves.parse_wave`, `waves.Wave`, `waves.Task` (`creates`, `modifies`, `tests`, `uses`, `produces`, `requirements`, `text`, `problems`), `waves.parse_index` (piano 1C-1); `requirements.load`, `Requirement.status` (Task 1); `config.load_parameters(...)["wave.max_tasks"]`.
- Produces: `waveplan.load_dir(root: Path, arg: str) -> tuple[list[waves.Wave], list[Detail]]` (cartella assente → `WAVES_NOT_FOUND` `fail`; file rifiutati → `WAVE_INVALID`); `waveplan.cycles(waves_: list[Wave]) -> list[list[str]]`; `waveplan.ancestors(waves_: list[Wave]) -> dict[str, set[str]]`; `waveplan.validate(root: Path, waves_: list[Wave], doc: Document, max_tasks: int) -> list[Detail]` (H15); CLI `wave-validate.py --waves D --requirements R`.

- [ ] **Step 1: Test che falliscono** (wave da `make_wave`, nella forma di 00 §5.2):
  - `test_valid_plan`: W01 (T01 produce `get_session() -> Session`) e W02 `depends_on: [W01]` (T01 usa `get_session()` (W01-T01)), REQ-0001 approvato citato, test e passi in ogni task, `## Controllo di uscita` in ogni wave → `pass`.
  - `test_cycles` (Review Focus 4): `W01 → W02 → W01` → un `DEPENDENCY_CYCLE` con `W01` e `W02` nel messaggio; `W03 depends_on [W03]` → `DEPENDENCY_CYCLE`; `depends_on [W09]` inesistente → `DEPENDENCY_UNKNOWN`; il controllo termina.
  - `test_file_overlap`: due task di W01 che modificano `./src/a.py` e `src/a.py` → `WAVE_FILE_OVERLAP`; lo stesso file in W01 e W02 → niente.
  - `test_iface_not_produced`: `Usa: get_user()` senza produttore → rilievo; produttore `W02-T01` nella stessa wave W02 → rilievo; produttore in W01 che non lo produce → rilievo; produttore in W01 non tra le dipendenze di W03 → rilievo.
  - `test_coverage_and_tasks`: REQ-0002 approvato non citato → `REQ_NOT_COVERED`; REQ-0003 `bozza` non citato → niente; task senza file `test` → `TASK_WITHOUT_TEST`; task senza passi `- [ ]` → `TASK_WITHOUT_EXIT`; wave senza `## Controllo di uscita` → `TASK_WITHOUT_EXIT` con `where` = file; 6 task con `wave.max_tasks` 5 → `WAVE_TOO_LARGE`; task con `REQ-0099` → `UNDEFINED_ID` (`warning`).
  - `test_index_mismatch_and_invalid_file`: `00-indice.md` con `waves: [W01, W02, W03]` e due wave → `WAVE_INDEX_MISMATCH` (`warning`); un `wave-09.md` senza frontmatter → `WAVE_INVALID` e le altre wave si controllano lo stesso.
  - `test_cli`: `--waves docs/waves/ --requirements <file>` → uscita 0 sul piano valido; cartella assente → uscita 1 `WAVES_NOT_FOUND`.
- [ ] **Step 2: Verifica che falliscono.** Run: `python -m pytest plugins/agentic-virtual-team/tests/test_waveplan.py -v` → FAIL.
- [ ] **Step 3: Implementa** `waveplan.py` (cicli con visita iterativa a tre colori; antenati transitivi per ogni wave) e lo script. Le voci `Usa` e `Produce` le dà già `avt.waves`: non rileggere i file.
- [ ] **Step 4: Aggiorna** `wave-planning/SKILL.md` (codici con il loro significato preciso, `DEPENDENCY_UNKNOWN`, `UNDEFINED_ID`, `WAVE_INDEX_MISMATCH`, `WAVES_NOT_FOUND`); togli lo script da `pending-scripts.yaml`; test di contratto: `["--waves", "docs/waves/", "--requirements", "r.md"]`.
- [ ] **Step 5: Verifica.** Run: `python -m pytest plugins/agentic-virtual-team/tests -q` → PASS.
- [ ] **Step 6: Commit.** `feat(wave-planning): wave-validate.py checks dependencies, files, interfaces and coverage`

---

### Task 14: `wave-graph.py` e `wave-size.py`

**Files:**
- Create: `skills/wave-planning/scripts/wave-graph.py`, `skills/wave-planning/scripts/wave-size.py`
- Modify: `lib/avt/waveplan.py`, `skills/wave-planning/SKILL.md`, `tests/pending-scripts.yaml`, `tests/test_contract_all_scripts.py`
- Test: `tests/test_waveplan.py`

**Interfaces:**
- Consumes: `waveplan.load_dir`, `waveplan.cycles` (Task 13); `config.load_parameters(...)["wave.max_plan_to_code_ratio"]`.
- Produces: `waveplan.critical_path(waves_: list[Wave]) -> list[str]`; `waveplan.mermaid(waves_: list[Wave], critical: list[str]) -> str`; `waveplan.sizes(root: Path, waves_: list[Wave]) -> tuple[list[dict], list[Detail]]` (H15); CLI `wave-graph.py --waves D` (extra `{"mermaid", "critical_path"}`), `wave-size.py --waves D` (extra `{"waves"}`).

- [ ] **Step 1: Test che falliscono:**
  - `test_critical_path`: W01 (2 task), W02 (1 task) e W03 (3 task) dipendono da W01, W04 (1 task) dipende da W02 e W03 → `critical_path == ["W01", "W03", "W04"]`; con W02 e W03 di 2 task ciascuna → `["W01", "W02", "W04"]` (parità: sequenza minore).
  - `test_mermaid`: il testo comincia con `graph TD`, contiene `W01 --> W03` e `class W01,W03,W04 critical`; un `name` con `"` viene scritto senza rompere l'etichetta.
  - `test_graph_cycle`: ciclo → uscita 1 `DEPENDENCY_CYCLE`, `mermaid` assente.
  - `test_sizes`: W01 con un task il cui file `src/a.py` esiste con 40 righe non vuote e la cui sezione ha 20 righe non vuote → `ratio == 0.5`, `pass`; con file da 10 righe → `ratio == 2.0`, `PLAN_TOO_LONG`; i file di test non contano nel codice.
  - `test_sizes_no_code`: nessun file esistente → uscita 3 `CODE_NOT_AVAILABLE`, `ratio` nullo per ogni wave.
- [ ] **Step 2: Verifica che falliscono.** Run: `python -m pytest plugins/agentic-virtual-team/tests/test_waveplan.py -v -k "critical or mermaid or graph or sizes"` → FAIL.
- [ ] **Step 3: Implementa** le tre funzioni e i due script. Il cammino più lungo si calcola in ordine topologico con programmazione dinamica; le righe del task sono quelle di `Task.text`; i file del codice si leggono con il tetto di `MAX_INPUT_BYTES` (oltre si saltano con un `warning` `FILE_SKIPPED`); un percorso che esce dalla radice non si legge.
- [ ] **Step 4: Aggiorna** `SKILL.md` (come si legge il percorso critico; quando `wave-size.py` dà `not_run` e quando ripeterlo); via la frase sul piano 1C-3 da `wave-planning/SKILL.md`; togli i due script da `pending-scripts.yaml`; test di contratto: `["--waves", "docs/waves/"]` per entrambi.
- [ ] **Step 5: Verifica.** Run: `python -m pytest plugins/agentic-virtual-team/tests -q` → PASS.
- [ ] **Step 6: Commit.** `feat(wave-planning): wave-graph.py and wave-size.py`

---

### Task 15: README e controllo finale

**Files:**
- Modify: `README.md` (del plugin), `agents/*.md` solo se dicono che uno di questi script non c'è
- Test: suite completa

- [ ] **Step 1: README.** Aggiungi i 17 script alla tabella degli script (una riga per sottocomando, comando d'esempio nella forma esatta e opzioni prese dall'`argparse` reale), una sezione **Requisiti, architettura e wave** (formato del documento dei requisiti e campo `Interfaccia`, convenzione del corsivo, modello C4 nei due formati e collegamento ai requisiti, ADR e sostituzione, motori Spectral e oasdiff facoltativi) e aggiorna l'introduzione con la fase 1C-3.
- [ ] **Step 2: Verifica degli elenchi.** `tests/pending-scripts.yaml` non ha più righe `1C-3` (restano 16 righe `1C-4`); `grep -rn "1C-3" plugins/agentic-virtual-team/skills plugins/agentic-virtual-team/agents` non trova frasi che descrivono come mancante uno script di questo piano.
- [ ] **Step 3: Suite completa.** Run: `python -m pytest -q` dalla radice → tutti PASS (841 del piano 1C-2 più i nuovi).
- [ ] **Step 4: Commit.** `docs: README for requirements, architecture and wave scripts`
