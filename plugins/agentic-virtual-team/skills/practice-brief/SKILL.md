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

1. **Pratiche pertinenti** del catalogo (`conoscenza/buone-pratiche/`, voci `BPR`): scelte per linguaggio, framework e tag dei task (per esempio `pagamenti`, `async`). Per ognuna: ID, regola in una riga, un esempio giusto e uno sbagliato, brevi.
2. **Lezioni attive** collegate (`LES-n`), una riga ciascuna.
3. **Convenzioni del progetto**, dal `codebase_fingerprinter` del contesto.

Lunghezza massima: `practice_brief.max_lines` (80 di default, da `calibrazione/parametri.yaml`). Il brief si tiene davvero in memoria solo se è breve: se supera il limite, togli le pratiche meno pertinenti, non gli esempi delle più importanti.

## 2. Procedimento

1. Leggi l'elenco dei task della wave e ricava linguaggi, framework e tag (file della wave, blocco Interfacce).
2. Genera il brief per ogni linguaggio:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/practice-brief/scripts/practice-brief.py" --root "${CLAUDE_PROJECT_DIR}" --wave <W> --lang <linguaggio>
```

   - `NO_PRACTICES_FOR_LANG` è un avviso: nel catalogo non c'è nulla per quel linguaggio. Il brief contiene allora solo lezioni e convenzioni, e lo scrivi nel `summary`.
   - `CATALOG_MISSING`: il catalogo non esiste. Non inventare pratiche: chiudi con `NEEDS_CONTEXT` indicando che serve il catalogo (lo cura `KnowledgeCurator`; le pratiche di un progetto nuovo partono dalle guide ufficiali del linguaggio).

3. Controlla la lunghezza:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/practice-brief/scripts/brief-size.py" --root "${CLAUDE_PROJECT_DIR}" --file stato/wave/<W>-buone-pratiche-<linguaggio>.md
```

   `BRIEF_TOO_LONG`: riduci e ripeti. Non consegni un brief oltre il limite.

4. Elenca nel `summary` i file prodotti: il manager li cita nel brief di ogni task (`task-brief.py`).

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
| `practice-brief.py --wave W --lang L` | seleziona dal catalogo le pratiche per linguaggio, framework e tag dei task e scrive il brief | `NO_PRACTICES_FOR_LANG` (avviso), `CATALOG_MISSING` |
| `brief-size.py --file F` | verifica la lunghezza rispetto a `practice_brief.max_lines` | `BRIEF_TOO_LONG` |

Gli script sono in consegna nel piano 1C-4. Se mancano o danno `not_run`, dichiaralo nel `summary`: il brief non è stato prodotto e gli sviluppatori lo scrivono nel report come "non letto, assente". Non è mai un successo.
