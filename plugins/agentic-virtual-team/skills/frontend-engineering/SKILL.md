---
name: frontend-engineering
description: Frontend method for Agentic Virtual Team developers - small components, local state before global, centralized API calls, loading and error handling, baseline accessibility, load performance and design-system tokens - with per-framework references and a bundle size check.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# frontend-engineering

## Quando usare questa skill

Quando implementi un task di interfaccia web: pagine e componenti. La precarica `FrontendEngineer`. Il flusso del task (lettura, prenotazione dei file, test, report) è in `dev-tracking`; qui c'è il metodo per scrivere l'interfaccia.

## Componenti piccoli

- Un componente ha una sola responsabilità e un nome che la dice.
- Un componente che cresce oltre ciò che si legge a colpo d'occhio si divide, ma solo se la divisione ha un senso proprio (`overengineering-guardrails`).
- Usa i componenti del design system del progetto. Mai colori, spaziature o font scritti a mano fuori dai token del design system.

## Stato

- Prima lo stato locale del componente.
- Lo stato globale solo se più parti lontane dell'interfaccia lo condividono davvero.
- Lo stato che viene dal server non si copia in uno stato locale senza motivo.

## Chiamate alle API

- Tutte le chiamate passano da un solo strato (client o funzioni dedicate), non sparse nei componenti.
- Il tipo dei dati segue il contratto (`contract-first`): non inventare campi.
- Ogni chiamata ha una gestione di caricamento e una di errore.

## Caricamento ed errori

Ogni vista che dipende da dati ha tre stati visibili: caricamento, errore (con un modo per riprovare) e vuoto. Il messaggio di errore è comprensibile e non mostra dettagli interni.

## Accessibilità di base

Sempre, in ogni componente:

- Ogni campo ha un'etichetta associata.
- Ogni elemento interattivo si raggiunge e si usa da tastiera, con il focus visibile e in ordine logico.
- Il contrasto del testo rispetta il design system; il significato non dipende solo dal colore.
- Immagini con testo alternativo; elementi HTML semantici prima dei ruoli ARIA.

## Prestazioni del caricamento

- Carica solo ciò che serve alla pagina; carica le parti pesanti su richiesta.
- Immagini della dimensione giusta.
- Nessuna dipendenza nuova per un problema piccolo: annunciala nel `summary` "tramite il manager" prima di aggiungerla.
- Controlla la dimensione dei bundle (vedi Script).

## Riferimenti per framework

Carica solo il riferimento del framework in uso, indicato da `project.yaml` o dal brief.

- React: `references/react.md`
- Vue, Angular, Svelte: riferimento non ancora disponibile: segnalalo nel report.

Se il framework del progetto non è nell'elenco, dillo nel report e segui i principi di questa skill.

## Script

```
python "${CLAUDE_PLUGIN_ROOT}/skills/deterministic-checks/scripts/run-checks.py" --root "${CLAUDE_PROJECT_DIR}" run --level 2 --files <file1> <file2>
```

```
python "${CLAUDE_PLUGIN_ROOT}/skills/frontend-engineering/scripts/bundle-size.py" --root "${CLAUDE_PROJECT_DIR}" --build <cartella di build> [--limit-kb <KB>]
```

| Comando | Cosa fa | Codici |
|---|---|---|
| `run-checks.py run --level 1-2 [--files ...]` | controlli del livello indicato | `CHECK_FAILED`, `TOOL_NOT_INSTALLED` |
| `bundle-size.py --build D [--limit-kb N]` | peso gzip dei file `.js`, `.mjs`, `.css` sotto `D` rispetto al limite (`frontend.bundle_max_kb`, default 300 KB) | `BUNDLE_TOO_LARGE`, `BUILD_NOT_FOUND`, `INPUT_OUTSIDE_ROOT`, `INPUT_UNREADABLE`, `INPUT_TOO_LARGE` (`fail`); `NO_BUNDLE_FILES` (avviso, `not_run`); `FILE_SKIPPED` (avviso); `ARGS_INVALID`, `PARAMETER_INVALID` (`error`) |

Se uno script manca o dà `not_run`, dichiaralo nel report: il controllo non è eseguito e non è un successo.

## Riferimenti

- `references/react.md`
