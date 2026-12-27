---
name: review-architecture
description: Checklist of the Agentic Virtual Team architecture reviewer - SOLID violations, code smells, layer boundaries, import cycles, dependency inversion and design patterns proposed only when they remove real complexity - with a deterministic import-cycle and layer check, and explicit cases where a cycle, a violation or a missing pattern is not a problem.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# review-architecture

## Quando usare questa skill

Quando sei `ArchitectureDesignPattern` e revisioni nuovi moduli o cambi di dipendenze tra moduli. Segui il procedimento di `review-protocol`; prima di proporre un pattern applica `overengineering-guardrails`.

La domanda è una: **quale modifica futura, già prevedibile, questa struttura rende costosa o rischiosa?** Senza un caso concreto non hai un rilievo.

## 1. Prima gli strumenti

```
python "${CLAUDE_PLUGIN_ROOT}/skills/context-pack/scripts/repo-index.py" --root "${CLAUDE_PROJECT_DIR}" build --incremental
python "${CLAUDE_PLUGIN_ROOT}/skills/review-architecture/scripts/import-rules.py" --root "${CLAUDE_PROJECT_DIR}"
```

Il primo aggiorna l'indice del codice; senza, il secondo risponde `INDEX_STALE`. Non usare `--paths`: un indice parziale vale come vecchio.

Gli strati si dichiarano in `project.yaml`, dall'alto al basso. Uno strato importa solo sé stesso e quelli **dopo** di lui:

```yaml
architecture:
  layers:
    - {name: api, globs: ["src/api/**"]}
    - {name: servizi, globs: ["src/servizi/**"]}
    - {name: dati, globs: ["src/dati/**"]}
```

Da 2 a 20 strati, 10 globs per strato e 50 in tutto; per glob al massimo 3 caratteri jolly, di cui 2 `**`, e niente `{}` o `[]`. La dichiarazione spetta ad `ArchitectureLead`: se manca, controlli solo i cicli e lo scrivi nel verdetto. Non dedurre tu gli strati dai nomi delle cartelle per poi contestarne la violazione.

Leggere l'esito:

- `fail`: ogni `IMPORT_CYCLE` e `LAYER_VIOLATION` è un **ingresso**, non ancora un rilievo. Apri i file, trova la riga dell'import (`grep -n`) e giudica con i punti 2.4 e 2.6.
- `not_run`: l'esito vale solo per la parte letta. Riporta nel verdetto che cosa manca (gli avvisi lo dicono) e guarda a mano gli import cambiati nel diff. Se il diff tocca solo linguaggi in `checked` e nessun avviso riguarda i suoi file, puoi scrivere "controllato per i file del diff"; lo stato resta `not_run`. Gli avvisi mostrano solo 5 esempi: se sono di più, cerca tu gli import del diff.
- `pass`: nessun ciclo tra gli import che lo script vede, non "architettura a posto".

Lo script riporta un ciclo per ogni gruppo di file legati tra loro, il più corto che passa dal primo file. Sciolto quello, si rilancia.

Se esistono i requisiti e il modello dei componenti, controlla che il modulo nuovo abbia un posto nel modello:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/architecture-design/scripts/trace-matrix.py" --root "${CLAUDE_PROJECT_DIR}" --requirements <requisiti.md> --model <modello.mmd o .dsl>
```

## 2. Checklist (le sei competenze)

### 2.1 Principi SOLID (`solid-design`)

| Principio | Segnala quando | Prova |
|---|---|---|
| Responsabilità singola | la classe cambia per ragioni di persone o parti diverse (formato del report **e** calcolo delle tasse) | i due gruppi di metodi che non condividono campi, oppure due commit recenti con ragioni diverse |
| Aperto/chiuso | il diff aggiunge un ramo alla **stessa** catena `if tipo ==` presente in almeno altri due punti | file e riga di ogni catena |
| Sostituzione di Liskov | una sottoclasse solleva `NotImplementedError`, restringe gli ingressi o cambia il significato del risultato | il chiamante che riceve la classe base e si rompe |
| Segregazione delle interfacce | chi implementa è costretto a metodi vuoti | i metodi vuoti |
| Inversione delle dipendenze | vedi 2.5 | |

Una violazione di Liskov raggiungibile da un chiamante è un errore di correttezza: `important`, o `critical` su un percorso principale. Le altre sono `important` solo se il diff le crea o le peggiora in modo misurabile (il terzo ramo, il terzo punto da modificare), altrimenti `minor`.

### 2.2 Odori del codice (`code-smell`)

- **Oggetto tuttofare**: conta le ragioni di cambiamento e chi lo importa, non le righe. 800 righe coese (un parser) non sono un rilievo; 200 righe che toccano database, posta e formattazione sì.
- **Invidia di funzionalità**: un metodo usa soprattutto i dati di un'altra classe. Correzione: spostarlo.
- **Modifica a pioggia**: per un solo concetto il diff tocca molti file con la stessa piccola modifica. Prova: l'elenco dei file del diff. È il segnale più affidabile che manca un punto unico.
- **Parametro booleano che sceglie tra due comportamenti**: due funzioni, se i chiamanti passano sempre una costante.

Gravità: `minor`, tranne la modifica a pioggia in cui un punto è stato dimenticato (`important`, con il punto dimenticato come prova).

### 2.3 Pattern (`pattern-design`)

Proponi un pattern solo se **tutte** queste condizioni sono vere:

1. Le varianti esistono già nel codice o in un requisito approvato: almeno tre, o due più una nel piano delle wave.
2. Il codice dopo è più semplice: meno punti da toccare per la prossima variante, e sai dire quali.
3. Non basta una funzione, un dizionario `tipo -> funzione` o un parametro.
4. Passa `guardrail-check.py` (skill `overengineering-guardrails`) quando qualcuno scrive il diff.

Quando **non** proporlo:

| Tentazione | Perché no |
|---|---|
| Strategy con una sola implementazione | è un'interfaccia senza scelta: tieni la funzione |
| Factory per un costruttore con due parametri | il costruttore è già la fabbrica |
| Repository sopra un ORM che fa già da repository | un livello che inoltra e basta |
| Singleton per una configurazione | un oggetto creato all'avvio e passato come parametro si prova meglio |
| "Così domani potremo cambiare database" | nessun requisito lo dice |

Vale anche al contrario: un pattern **introdotto dal diff** senza queste condizioni è un rilievo `important` se aggiunge 3 o più livelli o viola il brief, altrimenti `minor`. La correzione è toglierlo.

Esempio: al posto di `Formatter`, `CsvFormatter` e `FormatterFactory` basta `FORMATI = {"csv": scrivi_csv, "json": scrivi_json}`.

### 2.4 Confini tra strati (`layering`)

Cerca: SQL o sessioni ORM nel controller, oggetti della richiesta HTTP nel servizio, regole di business nel repository o nella vista, entità del database restituite come risposta dell'API.

- Una di queste mescolanze: `important` se la introduce il diff e sai mostrare il costo (l'API espone un campo del database, la regola non si prova senza HTTP), altrimenti `minor`. Vale anche senza `architecture.layers`: gli strati dichiarati riguardano la direzione degli import, non che cosa fa il codice.
- `LAYER_VIOLATION` introdotta dal diff: `important`. È un vincolo scritto del progetto, e vale anche per un import di soli tipi.
- Già presente prima del diff: non è un rilievo del task. Riportala una volta nel `summary`.
- La regola è sbagliata, non il codice (per esempio il file che collega i componenti all'avvio importa tutto per mestiere): dillo ad `ArchitectureLead` tramite il manager. Quel file va nello strato più alto; non si chiede di complicare il codice.
- `LAYER_AMBIGUOUS`, `LAYER_EMPTY`, `LAYER_UNKNOWN`: problemi della dichiarazione, non del codice. Vanno nel `summary`.

Un passaggio che inoltra soltanto (controller → servizio di una riga → repository) è corretto se il progetto ha scelto gli strati stretti; non chiedere di aggiungerlo dove il progetto non lo usa.

### 2.5 Inversione delle dipendenze (`dependency-inversion`)

Un'astrazione serve dove il disaccoppiamento serve davvero: un servizio esterno da sostituire nei test, due implementazioni reali, una regola di dominio che oggi importa un client HTTP o un driver. Segnala:

- il dominio che crea da sé il client esterno, così che il test unitario richiede la rete (prova: il test che lo sostituisce con un `patch` sul modulo, o l'assenza del test);
- l'astrazione che perde: l'interfaccia espone tipi del fornitore (`def salva(self, s3_client)`);
- l'interfaccia nel posto sbagliato: appartiene a chi la usa, non a chi la implementa.

Gravità: `important` se il problema lo introduce il diff e il costo è mostrato (il test richiede la rete, cambiare fornitore tocca i chiamanti), altrimenti `minor`.

Non segnalare la dipendenza diretta da libreria standard, logger, tipi di dati o una libreria stabile usata in un solo modulo. Non chiedere un contenitore di iniezione: basta un parametro.

### 2.6 Cicli di importazione (`import-cycle`)

Lo script conta anche gli import dentro le funzioni; un ciclo che si chiude solo con import di tipi è un avviso. Prima di registrare un rilievo guarda **come** sono fatti gli import del ciclo:

| Il ciclo passa da | È un problema? |
|---|---|
| Python: `from x import nome` al caricamento, anche se il nome serve solo dentro le funzioni; ovunque: uso immediato del nome (classe base, decoratore, costante) | sì, `important`: dipende da chi viene importato per primo e può fallire con un modulo caricato a metà. `critical` se hai visto l'errore all'avvio |
| Python `import modulo` o import ES, con i nomi letti solo dentro le funzioni | funziona oggi, perché il nome si cerca alla chiamata; `important` se lo crea il diff e i moduli stanno in componenti diversi, altrimenti `minor` |
| un import dentro una funzione, messo lì per evitare il ciclo | `minor`: il debito è reale ma il codice è sicuro. Nessun rilievo se un commento lo motiva e i due file sono dello stesso componente |
| `if TYPE_CHECKING:` o `import type` | no. A esecuzione l'import non esiste. Diventa un rilievo solo se i due file stanno in strati diversi (2.4) |
| `__init__.py` o `index.ts` che riesporta e un file dello stesso pacchetto che importa dal pacchetto | di solito `minor`: si importa dal file, non dal riesportatore. `important` se una variabile può risultare `undefined` al caricamento |

Come romperlo, dal meno costoso: importare dal file giusto invece che dal riesportatore; spostare il nome condiviso nel file più basso; estrarre il nome in un terzo file **solo se ha un senso proprio** (mai `common` o `utils`); passare il valore come parametro; invertire la dipendenza. L'import ritardato è l'ultima scelta: nasconde il ciclo, non lo toglie.

Un ciclo i cui import non sono nelle righe aggiunte dal diff esisteva già: va nel `summary`.

## 3. Che cosa lo script non vede

- Linguaggi diversi da Python, JavaScript e TypeScript: `PARSER_MISSING` se l'indice li conosce, silenzio se non li conosce (per esempio `.vue` e `.svelte` non importati da nessuno). Usa lo strumento del progetto, se c'è (in Go il compilatore rifiuta già i cicli).
- Import calcolati (`importlib`, `import(variabile)`) e moduli dichiarati per nome in una configurazione.
- Alias dichiarati solo nel bundler (Vite, webpack, Jest). Quelli di `tsconfig.json` e i pacchetti dello stesso monorepo non si seguono, ma danno `IMPORTS_NOT_CHECKED`.
- Il passaggio da `__init__.py` quando si importa un sottomodulo.
- Un file Python con il nome di un modulo standard (`types.py`) fuori dalla radice: `import types` conta come libreria standard.
- JavaScript e TypeScript si leggono senza un parser: il testo di JSX e certe espressioni regolari possono far sembrare commento o stringa del codice vero. Un `import` o `require` che si vede solo nel testo grezzo non diventa un arco, ma rende il file incerto: `FILE_SKIPPED` (`not_run`), e apri il file per controllarlo. Non rendono incerto il file gli import commentati a inizio riga, dopo `{/*` o dopo ` //` a fine riga, né quelli in stringhe e modelli usati come valore. Lo rendono incerto anche se innocui: `f(); /* import('./b') */`, un modello con `${…}` che contiene un import, un import citato in un modello con etichetta. Resta possibile perdere un import se il testo di JSX imita proprio una di quelle forme (una riga di testo che comincia con `/*` o ` //`).
- `require.resolve`, `import.meta.glob` e `oggetto.require` non sono contati.

## 4. Non è un rilievo

- Duplicazione di due occorrenze simili: aspetta la terza, o la prova che cambiano insieme.
- Test, script e migrazioni che importano da tutti gli strati.
- Stile, nomi e codice morto: sono di `BestPracticeIdiomatic`.
- Una scelta registrata in un ADR attivo: se la ritieni sbagliata scrivilo nel `summary`, non nei rilievi.
- Una struttura che il brief non chiede di toccare.

Passa ad altri: complessità degli algoritmi a `InductionAlgorithmic`; lock e risorse condivise a `ResourceConcurrency`; contratti e documentazione a `DocAPIContract`; dipendenze esterne a `IntegrationDependencies`; tecnologie superate a `LegacyModernization`.

## 5. Scrivere il rilievo

Categorie: `solid-design`, `code-smell`, `pattern-design`, `layering`, `dependency-inversion`, `import-cycle`. Solo quelle in `-design` ammettono `line: null`. L'`evidence` contiene il costo concreto; il `suggested_fix` è il passo più piccolo che lo toglie.

```yaml
level: project
author: ArchitectureDesignPattern
reviewer: ArchitectureDesignPattern
wave: W03
task: W03-T02
severity: important
category: layering
file: src/dati/ordini.py
line: 4
evidence: "Lo strato dati importa src/api/schemi.py (riga 4, aggiunta dal diff) per usare OrdineResponse: ogni cambio della risposta HTTP tocca le query"
tool_result: "import-rules:LAYER_VIOLATION"
suggested_fix: "Restituire l'entita Ordine e convertirla in OrdineResponse in src/api/ordini.py"
confidence: 0.9
status: open
resolution: null
duplicate_of: null
```

Se la correzione richiede di spostare file di altri task, elencala come "non verificabile dal diff" con la domanda precisa: decide il responsabile.

## Script

| Comando | Cosa fa | Codici |
|---|---|---|
| `import-rules.py` | cicli di importazione e violazioni di `architecture.layers`, dall'indice del codice | `IMPORT_CYCLE` (`fail`; avviso se di soli tipi), `LAYER_VIOLATION`, `LAYER_AMBIGUOUS` (`fail`); `INDEX_STALE`, `NO_FILES`, `PARSER_MISSING`, `FILE_SKIPPED`, `SYMLINK_SKIPPED`, `IMPORTS_NOT_CHECKED` (`not_run`); `LAYER_EMPTY` (`not_run` se lo strato è vuoto, avviso per un singolo glob); `LAYER_UNKNOWN` (avviso; `not_run` se nessuna importazione è tra due strati noti); `LAYERS_NOT_CONFIGURED` (nota); `CONFIG_INVALID` (`error`) |
| `repo-index.py build --incremental` (skill `context-pack`) | aggiorna l'indice | vedi `context-pack` |
| `trace-matrix.py` (skill `architecture-design`) | componenti senza requisito e requisiti senza componente | `REQ_UNCOVERED`, `COMPONENT_ORPHAN` |

Extra di `import-rules.py`: `files`, `checked` e `unchecked` (file per linguaggio), `edges`, `edges_judged` (importazioni tra due strati noti), `layers`, `cycles_total`, `type_cycles_total`, `violations_total`. Se dà `not_run` o `error`, dichiaralo nel verdetto e fai la checklist lo stesso: non è mai un successo.
