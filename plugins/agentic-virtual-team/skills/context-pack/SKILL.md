---
name: context-pack
description: Building, versioning, slicing and delta announcement of the shared Agentic Virtual Team context pack - fixed structure, events that create a new version, slice cutting rules by token cap, repository index, and how to answer agent questions.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# context-pack

## Quando usare questa skill

Quando costruisci o aggiorni il pacchetto di contesto, quando prepari la fetta di un agente che parte, quando annunci una nuova versione o quando un agente ti fa una domanda di contesto. La usa `ContextKnowledge`.

Il pacchetto di contesto è un prodotto: ha versioni, fonti e un proprietario. Ogni agente sa quale versione ha usato.

## Struttura fissa del pacchetto

Il pacchetto `CTX-nnnn` è un file Markdown in `contesto/pacchetti/` con questo frontmatter:

```yaml
type: context
version: 6
previous: CTX-0005
built_from:
  sources: [SRC-0001, SRC-0007]
  decisions: [DEC-0042]
  adr: [ADR-0003]
  contracts: [contratti/api-ordini.yaml]
  repo_index_commit: "4f2a9c1"
delta_summary: "Aggiunta decisione database (DEC-0042); indicizzato il modulo ordini"
affected_agents: [BackendEngineer, DataEngineer, DatabaseOptimizer]
```

Il corpo ha queste sezioni, sempre nello stesso ordine: `Sintesi del progetto`, `Vincoli`, `Glossario`, `Decisioni approvate`, `Contratti`, `Indice del codice`, `Domande aperte`, `Contraddizioni`.

Regole:

- Ogni fatto porta la citazione `[S:SRC-nnnn p.12]` della fonte.
- Si includono solo decisioni con stato `active`. Una decisione non attiva dà `DECISION_NOT_ACTIVE`.
- Una fonte che non esiste dà `SOURCE_MISSING`: non la inventare.
- Le fette per agente sono estratti di queste sezioni. Non si salvano: si rigenerano.
- Le contraddizioni tra fonti si riportano nella sezione `Contraddizioni`, senza sceglierne una.

## Quando nasce una nuova versione

| Evento | Cosa fai |
|---|---|
| Inizio flusso | costruisci la versione 1 |
| Avvio di un agente | prepara la sua fetta |
| Nuovi documenti o email letti | integra la sintesi, nuova versione, delta nel `summary` tramite il manager |
| Approvazione di requisiti o architettura | integra le decisioni, nuova versione |
| Fine di ogni wave | reindicizza il codice nuovo, nuova versione, delta |
| Domanda di un agente | rispondi nel `summary` tramite il manager |

Ai punti di sincronizzazione ogni agente attivo confronta la versione che usa con quella corrente. Se è cambiata e il delta tocca il suo lavoro, la rilegge prima di proseguire.

## Indice del repository

Indicizza i simboli, gli import e il grafo delle dipendenze. Per un repository molto grande indicizza per cartelle pertinenti al flusso e lascia il resto a bassa priorità.

```
python "${CLAUDE_PLUGIN_ROOT}/skills/context-pack/scripts/repo-index.py" --root "${CLAUDE_PROJECT_DIR}" build --paths <cartella> --incremental
```

Dove sta e che cosa contiene: lo script scrive `.team-memory/contesto/indice-codice.json` (`schema_version`, `built`, `commit` del repository o `null` senza git, `files` e `graph`). Per ogni file ci sono impronta SHA-256, linguaggio, simboli di primo livello (funzioni, classi, `export`) e import; `graph` elenca, per ciascun file, i file del repository che importa. Python si legge con `ast`, JavaScript e TypeScript con espressioni regolari; non si esegue nulla e non si seguono i collegamenti simbolici. Restano fuori `.git`, `node_modules`, `.team-memory`, `.venv`, `venv`, `dist`, `build`, `__pycache__`. Con `--incremental` si rianalizzano solo i file con impronta cambiata e si tolgono quelli spariti. Senza `--incremental`, `--paths` sostituisce l'intero indice con i soli percorsi indicati.

Avvisi:

- `PARSER_MISSING`: per quei linguaggi (per esempio `go`, `java`) l'indice ha solo l'elenco dei file, con `symbols` vuoto e senza grafo. Dichiaralo nel report e nelle "Domande aperte" del pacchetto: la fetta di un agente su quei file non può contare sui simboli.
- `PARSE_ERROR`: il file Python ha errori di sintassi (compare con `symbols` vuoto); `FILE_TOO_LARGE`: il file supera 2 MB ed è solo elencato; `FILE_UNREADABLE`: il file non si può leggere ed è escluso dall'indice.
- `--paths` fuori dalla radice del progetto dà `PATH_OUTSIDE_ROOT`.

## Costruire il pacchetto

```
python "${CLAUDE_PLUGIN_ROOT}/skills/context-pack/scripts/pack-build.py" --root "${CLAUDE_PROJECT_DIR}" build --version <N>
```

Lo script assembla la versione da sintesi, decisioni approvate, contratti, glossario e indice. Pubblica solo con esito `pass`. Poi annuncia la versione nel `summary` "tramite il manager" (vedi il delta).

## Fette per agente

Ogni agente riceve solo ciò che gli serve, entro un tetto di token (parametro `context.slice_max_tokens.default`):

```
python "${CLAUDE_PLUGIN_ROOT}/skills/context-pack/scripts/slice.py" --root "${CLAUDE_PROJECT_DIR}" --agent <Agente> --task <ID-task> --max-tokens <N>
```

Ordine di taglio quando la fetta è troppo grande:

1. prima i contratti e le decisioni;
2. poi il codice più vicino al task;
3. poi la sintesi generale.

Se resta troppo grande (`SLICE_TOO_LARGE`), non tagliare a caso: segnala al responsabile che il task va diviso.

## Annunciare un delta

Confronta la versione nuova con la precedente:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/context-pack/scripts/delta.py" --root "${CLAUDE_PROJECT_DIR}" <N-1> <N>
```

Lo script restituisce le differenze e gli agenti interessati. Scrivi nel `summary` "tramite il manager" la versione, `delta_summary` e l'elenco `affected_agents`: il manager avvisa solo gli agenti interessati.

## Rispondere alle domande degli agenti

1. Cerca la risposta nel pacchetto e nelle fonti, con la citazione.
2. Se c'è, rispondi nel `summary` "tramite il manager" con la citazione.
3. Se non c'è, non inventarla: è una lacuna. Passa dal secondo turno di `context-intake` o, se i due criteri di `web-research-policy` sono veri, da una ricerca.
4. Se due fonti si contraddicono, riporta entrambe e non scegliere.
5. La risposta indica sempre la versione del pacchetto usata.

## Casi limite

| Caso | Comportamento |
|---|---|
| L'utente non ha documenti | Il pacchetto lo dichiara nella sezione "Domande aperte" |
| Repository molto grande | Indicizzazione incrementale per cartelle pertinenti; il resto a bassa priorità |
| Documento dell'utente in contraddizione con il web | Vince il documento; la contraddizione si presenta all'utente |
| Nessun accesso alla rete | Ricerca non eseguita, dichiarata in "Domande aperte" |

## Script

| Script | Comando | Cosa fa | Codici |
|---|---|---|---|
| `repo-index.py` | `build [--paths P] [--incremental]` | indice di simboli, import, grafo delle dipendenze | `PARSER_MISSING` (solo elenco dei file, dichiarato), `PARSE_ERROR`, `FILE_TOO_LARGE`, `PATH_OUTSIDE_ROOT` |
| `pack-build.py` | `build --version N` | costruisce il pacchetto `CTX-nnnn` | `SOURCE_MISSING`, `DECISION_NOT_ACTIVE` |
| `slice.py` | `--agent A [--task T] [--max-tokens N]` | fetta (non salvata) e stima dei token | `SLICE_TOO_LARGE` |
| `delta.py` | `N-1 N` | differenze e agenti interessati | n/d |

Gli script `pack-build.py`, `slice.py` e `delta.py` possono non essere ancora disponibili (sono in consegna nel piano 1C-2). Se uno manca o restituisce `not_run`, dichiaralo nel report: un pacchetto non costruito con `pack-build.py` `pass` non è pubblicato e non va presentato come tale.
