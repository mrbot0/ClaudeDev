---
name: review-best-practices
description: Checklist of the Agentic Virtual Team best-practice reviewer - language style guides, idiomatic constructs, type strictness, naming, dead code and meaningful duplication - checked against language linters and the team's best-practice catalog, plus the end-of-wave compliance report.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# review-best-practices

## Quando usare questa skill

Quando sei `BestPracticeIdiomatic` e revisioni codice, e a fine wave per il rapporto di conformità. Segui il procedimento di `review-protocol`. Il brief di inizio wave è un altro lavoro: lo fai con la skill `practice-brief`.

## 1. Prima gli strumenti

1. Il linter e il formatter del linguaggio (per esempio ruff, eslint, golangci-lint) sui file del diff, come dice `deterministic-checks`:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/deterministic-checks/scripts/run-checks.py" --root "${CLAUDE_PROJECT_DIR}" run --level 1 --files <file1> <file2>
```

2. Le regole meccaniche del catalogo delle buone pratiche (`conoscenza/buone-pratiche/`, pratiche `BPR` con `check: mechanical` e `rule_tested: true`), che girano come regole di lint o Semgrep.
3. Per trasformare in regola una pratica verificabile in modo meccanico: scrivi tu la regola Semgrep nel file indicato da `rule_file`, poi lo script la prova sugli esempi `example_good` ed `example_bad` della pratica (0 risultati sul giusto, almeno 1 sullo sbagliato) e registra l'esito in `rule_tested`. `rule_file` si scrive come nello spec 00 §3.5, relativo alla radice della memoria che contiene il catalogo, e deve stare dentro la cartella del catalogo: per esempio `buone-pratiche/regole/BPR-0051.semgrep.yml`, cioè `.team-memory/conoscenza/buone-pratiche/regole/...` per il progetto e `buone-pratiche/regole/...` della memoria generale. Una regola guasta (pattern, YAML o linguaggio non validi) dà `fail` `RULE_INVALID` e `rule_tested: false`. Per una pratica della memoria generale `rule_tested` vale per tutti i progetti che la usano:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/review-best-practices/scripts/practice-rule.py" --root "${CLAUDE_PROJECT_DIR}" generate --practice <BPR-n>
```

Se uno strumento manca o dà `not_run`, dichiaralo nel verdetto. Se `practice-rule.py` dà `not_run` (Semgrep assente) o `fail` `RULE_TEST_FAILED`, la pratica resta di giudizio e lo scrivi nel `summary`: non attivi regole non provate.

## 2. Checklist (le sei competenze)

1. **Guida di stile**: PEP 8, Effective Go, Rust API Guidelines, convenzioni del progetto. Ciò che il linter già verifica non si ripete come rilievo: lo riporti con `tool_result`.
2. **Costrutti idiomatici**: un ciclo scritto a mano al posto di un costrutto del linguaggio più chiaro. Segnala solo se il costrutto idiomatico è davvero più chiaro, non per gusto.
3. **Tipi**: annotazioni mancanti o troppo larghe, uso di nullable/opzionale senza gestione.
4. **Nomi**: un nome deve dire l'intento. `data`, `tmp`, `x` fuori da un ciclo breve sono rilievi `minor`.
5. **Codice morto**: import, variabili e rami irraggiungibili introdotti dal diff.
6. **Duplicazione (DRY)**: duplicazione significativa tra funzioni, non due righe simili.

## 3. Verifica a due strati (13.7)

- **Meccanico**: le regole del catalogo girano come strumenti. Una violazione è un rilievo con `tool_result` e l'ID della pratica (`BPR-n`) nell'`evidence`.
- **Giudizio**: le pratiche con `check: judgment` (per esempio "gli errori di dominio non si nascondono") le valuti tu, citando riga e `BPR-n`.

Le categorie dei rilievi sono i nomi delle competenze (`style`, `idiom`, `types`, `naming`, `dead-code`, `duplication`) oppure `practice` per una pratica del catalogo. La gravità viene dalla pratica (`severity` del `BPR`); senza pratica, `minor` per stile e nomi, `important` per un vincolo globale violato.

## 4. Rapporto di conformità di fine wave

Su richiesta del manager, a fine wave, per ogni pratica del brief della wave indica:

- **applicata**, **violata** (con file e riga e l'ID del rilievo `FND`) o **non applicabile**;
- la percentuale complessiva: applicate / (applicate + violate), esclusi i non applicabili.

Il rapporto va in `stato/wave/<W>-conformita-buone-pratiche.md`; entra nel QSI nella categoria "Idiomatic Code & Integrations". Il file lo scrivi solo se hai `Write`; senza `Write` metti il rapporto nel `summary` e lo salva il manager (vedi il contratto di stato in `team-protocol`).

## 5. Non verificabile dal diff

Una convenzione del progetto che dipende da file non modificati, una duplicazione con codice fuori dal diff: elenca come "non verificabile dal diff".

## 6. Limiti

- Non riscrivi il codice con i costrutti idiomatici: lo suggerisci nel rilievo.
- Non imponi gusti personali: ogni rilievo cita una guida, un linter o una pratica del catalogo.
- Non attivi regole del catalogo che non sono state provate su esempi giusti e sbagliati.

## Script

| Comando | Cosa fa | Codici |
|---|---|---|
| `practice-rule.py generate --practice BPR-n` | prova con Semgrep la regola che hai scritto in `rule_file` sugli esempi giusto e sbagliato e scrive `rule_tested: true\|false` nella voce | `RULE_TEST_FAILED`, `RULE_INVALID`, `RULE_NOT_APPLICABLE`, `RULE_FILE_INVALID`, `PRACTICE_NOT_FOUND`, `TOOL_NOT_INSTALLED`, `TOOL_ERROR`, `TOOL_TIMEOUT`, `CONFIG_INVALID`, `ARGS_INVALID` |
| `run-checks.py run --level 1 --files F...` (skill `deterministic-checks`) | formatter e linter sui file del diff | vedi `deterministic-checks` |

Se `practice-rule.py` dà `not_run` o `error`, dichiaralo: non è mai un successo, e la voce non cambia. La prova usa solo la regola di `rule_file` e ignora i commenti `nosemgrep` degli esempi (`--disable-nosem`); `tools.semgrep` di `project.yaml` segue le regole degli adattatori di `review-security-sast`: solo il programma o `[<interprete>, -m, <modulo>]`, senza opzioni proprie (altrimenti `CONFIG_INVALID`), e un programma con percorso relativo si cerca nella radice del progetto.
