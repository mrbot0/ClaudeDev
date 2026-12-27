---
name: dev-environment
description: Reproducible development environment for the Agentic Virtual Team - minimal devcontainer, pinned versions, deterministic tools per check level from project.yaml, libraries of the skill scripts, required MCP servers - with a check script and a trial devcontainer build.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# dev-environment

## Quando usare questa skill

Quando prepari o verifichi l'ambiente di sviluppo: prima wave, cambio di stack, strumenti mancanti. La precarica `DevEnvironment`.

## Verifica

Parti da qui e torna qui alla fine:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/dev-environment/scripts/env-doctor.py" --root "${CLAUDE_PROJECT_DIR}"
```

Confronta la macchina con `project.yaml`:

- i programmi di `checks` (livelli 1-4, `e2e`, `migrations`) e di `stack.package_managers`. Li cerca senza lanciarli;
- le versioni di `environment.versions`, con il comando di versione di ogni strumento;
- i server di `mcp.required` (errore se mancano) e `mcp.optional` (avviso).

Un server configurato non è per forza raggiungibile: lo prova la prima chiamata (`mcp-usage`). Lo script legge la configurazione, non i segreti: di una variabile mancante dice solo il nome.

## Versioni fissate

In `project.yaml`:

```yaml
environment:
  versions:
    node: "22"          # vale per 22.x, non per una versione di prova
    python: "3.12"      # vale per 3.12.x
    go: ">=1.22,<2"     # intervallo
```

Metti le versioni tra virgolette: senza, YAML legge 3.10 come 3.1. Usa le stesse versioni nel devcontainer, nei file del progetto (`.nvmrc`, `.python-version`, `engines`) e nella CI.

## Strumenti per livello

Installa solo ciò che `project.yaml` dichiara, con la versione fissata tra le dipendenze di sviluppo del progetto quando si può.

| Livello | Quando gira | Esempi |
|---|---|---|
| 1 | dopo ogni modifica | `ruff`, `prettier`, `eslint` |
| 2 | a fine comportamento | `mypy`, `tsc`, `pytest` |
| 3 | a fine wave | suite di test, `semgrep`, `gitleaks`, `osv-scanner` |
| 4 | su un ambiente di prova | `zap-baseline.py`, `k6`, `syft` |

Se un programma sta nell'ambiente del progetto indicalo in `tools`:

```yaml
tools:
  pytest: [python, -m, pytest]
```

## Librerie degli script

Gli script delle skill usano la libreria standard di Python e PyYAML. La lettura di alcuni documenti richiede le librerie facoltative di `document-ingestion` (PDF, vecchi file Excel, messaggi di Outlook): se mancano, `env-doctor.py` dà un avviso. Serve Python 3.11 o successivo per leggere i file TOML.

## Modello di devcontainer

`.devcontainer/devcontainer.json`, con solo ciò che serve:

```json
{
  "name": "progetto",
  "image": "mcr.microsoft.com/devcontainers/base:bookworm",
  "features": {
    "ghcr.io/devcontainers/features/node:1": { "version": "22" },
    "ghcr.io/devcontainers/features/python:1": { "version": "3.12" }
  },
  "postCreateCommand": "npm ci --ignore-scripts"
}
```

- Immagine con un'etichetta precisa, mai `latest`. Per una build identica nel tempo fissa anche l'impronta (`@sha256:...`).
- Nessun segreto nel file, nel `Dockerfile` o negli argomenti di build. Le credenziali le fornisce l'utente nell'ambiente.
- Niente `initializeCommand`, `privileged`, socket di Docker o cartelle personali montate, se il progetto non ne ha bisogno dimostrato.
- `postCreateCommand` installa dal lockfile, senza script di terzi.

## Prova del devcontainer

Costruire e avviare un devcontainer **esegue ciò che il progetto dichiara**: il `Dockerfile`, le `features`, i comandi del ciclo di vita. `initializeCommand` gira sulla macchina dell'utente, fuori dal contenitore. Prima elenca che cosa tocca la macchina, senza eseguire niente:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/dev-environment/scripts/devcontainer-build.py" --root "${CLAUDE_PROJECT_DIR}" --inspect
```

`--inspect` non giudica: mostra per intero `runArgs`, `build.options`, `mounts`, le `features` fuori da un piccolo elenco noto, i percorsi fuori dal progetto e le variabili d'ambiente lette dalla macchina. Non legge il `Dockerfile` né il contenuto delle `features`. Un'immagine, un `Dockerfile` o una feature possono chiedere privilegi e cartelle della macchina nei propri metadati (`devcontainer.metadata`): lo script non può verificarlo e lo dichiara con una voce `HOST_ACCESS` per ognuno. Usa solo immagini di cui l'utente si fida.

**Serve la conferma dell'utente** se il file non l'ha scritto il team in questa sessione, o se l'elenco contiene voci `HOST_ACCESS`. Mostragli l'elenco, il `Dockerfile` e gli eventuali file Compose, che `--inspect` nomina ma non analizza. Poi:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/dev-environment/scripts/devcontainer-build.py" --root "${CLAUDE_PROJECT_DIR}"
```

La prova non parte (`UNSAFE_COMMAND`) se contesto, `Dockerfile` o file Compose escono dal progetto, se la configurazione o un file Compose contiene un percorso di rete (`//server/x`), o se un file incluso con `include` o `extends` non si può seguire. Il `Dockerfile` e i file `.env` non si leggono: lanciare la prova su un progetto di cui non ti fidi resta un rischio.

La prova usa un contenitore proprio con un'etichetta casuale, o un progetto Compose con un nome casuale, e alla fine toglie solo quello. Le immagini costruite restano nella cache di Docker. La cartella del progetto è montata: ciò che scrivono i comandi del ciclo di vita, come `node_modules`, resta. Servono Docker avviato e la devcontainer CLI; senza, l'esito è `not_run`.

## Server MCP

- `MCP_UNAVAILABLE`: il server non è nella configurazione. Indica all'utente la voce da aggiungere.
- `MCP_AUTH_REQUIRED`: la configurazione cita una variabile d'ambiente non definita. La imposta l'utente: non chiedere il valore in chat.

## Installazioni

Dentro il contenitore o l'ambiente del progetto puoi installare ciò che `project.yaml` dichiara. Sulla macchina no: scrivi il comando esatto e chiedi l'approvazione.

## Script

| Comando | Cosa fa | Codici |
|---|---|---|
| `env-doctor.py` | strumenti, versioni e server richiesti | `TOOL_MISSING` (avviso per le librerie facoltative), `VERSION_MISMATCH`, `MCP_UNAVAILABLE`, `MCP_AUTH_REQUIRED`; `TOOL_ERROR`, `TOOL_TIMEOUT`; `not_run` `NO_CHECKS_CONFIGURED` |
| `devcontainer-build.py [--inspect]` | costruzione e avvio di prova | `BUILD_FAILED`, `START_FAILED`; avvisi `HOST_ACCESS`, `CLEANUP_INCOMPLETE`; `not_run` `DEVCONTAINER_NOT_FOUND`, `TOOL_NOT_INSTALLED`, `ENV_NOT_READY`, `UNSAFE_COMMAND` |

Un `not_run` o un `error` non è un successo: dichiaralo.
