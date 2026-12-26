---
name: practice-brief
description: How the Agentic Virtual Team best-practice reviewer composes the per-language best-practice brief at the start of each wave - only practices relevant to the wave's tasks, short right and wrong examples, linked lessons and project conventions - within a maximum length, so developers keep it in mind while writing.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# practice-brief

## Quando usare questa skill

All'inizio di ogni wave, prima che gli sviluppatori comincino, quando sei `BestPracticeIdiomatic`. Il brief serve a scrivere bene **prima**: gli sviluppatori lo leggono (è nella lettura obbligatoria di `dev-tracking`) e lo tengono presente per tutto il task. Il controllo del codice dopo la scrittura e il rapporto di conformità di fine wave sono in `review-best-practices`.

## 1. Che cosa produci

Per ogni linguaggio e framework dei task della wave, un file `stato/wave/<W>-buone-pratiche-<linguaggio>.md` con:

1. **Pratiche pertinenti** del catalogo (voci `BPR`): quelle il cui `applies_to` contiene il linguaggio o un framework di `stack.frameworks` di `project.yaml`, ordinate per `severity` (`critical`, `important`, `minor`) poi per ID. Per ognuna: `### BPR-n — titolo`, gravità, motivo, un esempio giusto e uno sbagliato in blocchi di codice (al massimo 2000 caratteri ciascuno).
   Il catalogo è `.team-memory/conoscenza/buone-pratiche/BPR-*.md` del progetto, poi `buone-pratiche/BPR-*.md` della memoria generale (`~/.claude/team-memory`): a parità di ID vince il progetto. Le voci illeggibili, troppo grandi (oltre 5 MB) o collegamenti si saltano con un avviso; una scansione legge al massimo 50 MB (oltre, `CATALOG_TRUNCATED`). Le lezioni si leggono con gli stessi controlli.
2. **Lezioni attive** collegate (`LES-n`), una riga ciascuna, nella sezione `## Lezioni collegate`: quelle con il linguaggio tra i `tags`.

Le **convenzioni del progetto** (dal `codebase_fingerprinter` del contesto) non stanno nel file: lo script non le scrive e tu non hai `Write` né `Edit`. Le riporti nel `summary` e il manager le mette nel prompt dei task.

Lunghezza massima: `practice_brief.max_lines` (80 di default, da `calibrazione/parametri.yaml`). Il brief si tiene davvero in memoria solo se è breve: se supera il limite, vedi `BRIEF_TOO_LONG` al punto 3 del procedimento.

## 2. Procedimento

1. Leggi l'elenco dei task della wave e ricava linguaggi, framework e tag (file della wave, blocco Interfacce).
2. Genera il brief per ogni linguaggio:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/practice-brief/scripts/practice-brief.py" --root "${CLAUDE_PROJECT_DIR}" --wave <W> --lang <linguaggio>
```

   - `--wave` è un ID `Wnn`, `--lang` un nome `[a-z0-9+#-]` di 1-30 caratteri (`python`, `typescript`, `c++`); altrimenti `ARGS_INVALID`. Wave inesistente → `WAVE_NOT_FOUND`. Lo script aggiunge la riga dei task della wave con file di quel linguaggio; le convenzioni del progetto le riporti tu nel `summary`.
   - `NO_PRACTICES_FOR_LANG` è un avviso: nel catalogo non c'è nulla per quel linguaggio. Il brief contiene allora solo le lezioni, e lo scrivi nel `summary`.
   - `CATALOG_MISSING`: il catalogo non esiste, oppure ogni sua cartella è stata rifiutata (collegamento, illeggibile); nessun file viene scritto. Non inventare pratiche: chiudi con `NEEDS_CONTEXT` indicando che serve il catalogo (lo cura `KnowledgeCurator`; le pratiche di un progetto nuovo partono dalle guide ufficiali del linguaggio).

3. Controlla la lunghezza:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/practice-brief/scripts/brief-size.py" --root "${CLAUDE_PROJECT_DIR}" --file .team-memory/stato/wave/<W>-buone-pratiche-<linguaggio>.md
```

   `BRIEF_TOO_LONG`: non puoi modificare il file. Segnalalo nel `summary` con le righe contate, il limite e le pratiche meno pertinenti da togliere: decide il manager. Non presentare come pronto un brief oltre il limite.

4. Elenca nel `summary` i file prodotti (il manager li cita nel brief di ogni task, `task-brief.py`) e, a parte, le convenzioni del progetto da mettere nei prompt dei task, in poche righe con la fonte.

## 3. Regole di contenuto

- Solo pratiche **pertinenti** ai task della wave. Una pratica non pertinente è rumore.
- Le pratiche meccaniche (`check: mechanical`) indicano anche la regola di lint che le verifica: la violazione emerge subito, a livello 1.
- Ogni esempio sta in poche righe. Gli esempi lunghi vanno nel catalogo, non nel brief.
- Non scrivere pratiche tue: se manca una pratica utile, proponila come voce `BPR` con `team-protocol` (`propose --area conoscenza`), non la metti nel brief senza fonte.

## 4. Non verificabile

Se il linguaggio di un task non è deducibile dal file della wave, non indovinare: `NEEDS_CONTEXT` con la domanda precisa.

## Script

| Comando | Cosa fa | Codici |
|---|---|---|
| `practice-brief.py --wave W --lang L` | seleziona dal catalogo le pratiche per linguaggio e framework e scrive `stato/wave/<W>-buone-pratiche-<L>.md`; uscita `file`, `practices` | `NO_PRACTICES_FOR_LANG` (avviso), `CATALOG_MISSING` (`fail`), `WAVE_NOT_FOUND`, `WAVE_INVALID` (`fail`), `ARGS_INVALID`, `OUTPUT_INVALID`, `STATE_LOCKED`, `CONFIG_INVALID` (`error`); avvisi `PRACTICE_UNREADABLE`, `PRACTICE_INVALID`, `INPUT_TOO_LARGE`, `CATALOG_TRUNCATED`, `PRACTICES_TRUNCATED`, `LESSONS_UNREADABLE`, `DETAILS_TRUNCATED` |
| `brief-size.py --file F` | conta le righe non vuote del file (dentro la radice) rispetto a `practice_brief.max_lines`; uscita `lines`, `max_lines` | `BRIEF_TOO_LONG` (`fail`), `INPUT_NOT_FOUND`, `INPUT_OUTSIDE_ROOT`, `INPUT_UNREADABLE`, `INPUT_TOO_LARGE` (`fail`), `PARAMETER_INVALID`, `CONFIG_INVALID` (`error`) |

Se uno script dà `error` o `not_run`, dichiaralo nel `summary`: il brief non è stato prodotto e gli sviluppatori lo scrivono nel report come "non letto, assente". Non è mai un successo.
