# Modello di ADR

File: `.team-memory/progetto/adr/ADR-nnnn.md`. Si crea con `adr.py new --title T`.

```markdown
---
schema_version: 1
id: ADR-0003
type: adr
level: project
author: ArchitectureModeling
created: 2026-10-17T19:40:00+02:00
status: proposed                     # proposed | active | superseded
requirements: [REQ-0014, REQ-0020, NFR-0004]
---

## Contesto
## Decisione
## Alternative considerate
## Conseguenze
```

## Cosa scrivere nelle sezioni

- **Contesto**: il problema e i requisiti di qualità che lo guidano, in poche righe.
- **Decisione**: la scelta, in una frase al presente ("Usiamo un monolite modulare su PostgreSQL").
- **Alternative considerate**: le altre alternative, ognuna con il motivo per cui non è stata scelta.
- **Conseguenze**: cosa diventa più facile, cosa più difficile, rischi accettati, cosa va riesaminato e quando.

## Regole

1. Un ADR per decisione.
2. Lo stato iniziale è `proposed`. Resta tale finché l'utente non approva; poi `ArchitectureLead` lo rende `active`.
3. Un ADR `active` non si modifica (`ADR_ACTIVE_IMMUTABLE`): si scrive un nuovo ADR e si sostituisce il vecchio con `adr.py supersede ADR-n --by ADR-m`. Il vecchio diventa `superseded`.
4. `requirements` elenca gli ID dei requisiti che guidano la decisione: una decisione senza requisito collegato è sospetta.
5. Gli ID non si inventano: si prendono da `adr.py new`.
