---
name: reviewer-routing
description: How the Agentic Virtual Team Quality Lead selects reviewers for a patch from the routing table, orders security and bug hunting after the code is complete, and passes reviewers what they need without biasing their findings.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# reviewer-routing

## Quando usare questa skill

Quando `QualityLead` deve scegliere i revisori per un task o per una wave. Non avvii tutti i revisori "così non ne manca nessuno": la tabella esiste per non sprecare posti e token.

## 1. Applica `routing.yaml`

La tabella `config/routing.yaml` associa ciò che la patch contiene ai revisori da attivare. Non la riscrivi a mente: la applica lo script.

```
python "${CLAUDE_PLUGIN_ROOT}/skills/reviewer-routing/scripts/route-reviewers.py" --root "${CLAUDE_PROJECT_DIR}" route --diff <pacchetto> [--tags <T1,T2>]
```

- `--diff` è il pacchetto di revisione del task (`review-package.py`, skill `wave-execution`).
- `--tags` porta i marchi dell'architettura (per esempio `pii`, `payments`).
- `reviewers` è la lista ordinata, con `priority` e la regola che ha attivato ciascun revisore. `before` elenca gli agenti da eseguire prima (per esempio `DependencyManager` se un manifest è cambiato senza il lockfile).
- `ROUTING_INVALID`: la tabella non è valida. Fermati e dichiaralo.

## 2. Priorità

Mettili in coda con `scheduler.py enqueue` (skill `team-scheduler`): priorità 2 per sicurezza e correttezza, 3 per tutto il resto. Se i revisori sono più dei posti liberi partono a gruppi in ordine di priorità e il gate attende tutti. Se un revisore scelto dalla tabella non è installato, dichiaralo e salta (skill `orchestrate-flow`). Se ne usi di diversi da quelli della tabella, serve un ruling registrato.

## 3. Prima il codice, poi sicurezza e bug hunting

Sicurezza e ricerca di bug partono solo quando il codice della wave è completo. Per ogni task bastano i revisori del task. L'ordine di una wave: `before` (per esempio `DependencyManager`), poi sicurezza e bug hunting, poi `RefactoringSynthesizer`, poi il controllo di uscita.

## 4. Che cosa passare ai revisori

- il brief del task;
- il report del task;
- il pacchetto di revisione (diff);
- i vincoli globali della wave, copiati **alla lettera**.

Non passare la tua opinione sul codice, né quali rilievi ti aspetti.

## 5. Divieto di pregiudicare i rilievi

Non istruire mai un revisore a ignorare un rilievo, a essere indulgente o a non guardare un'area. Non accettare un verdetto senza entrambe le parti (conformità e qualità). Non far rieseguire test già eseguiti sullo stesso codice.

## 6. Raccogliere i rilievi

1. Valida ogni rilievo (`findings.py validate`, skill `review-protocol`): senza prova non vale.
2. Elimina i duplicati (`dedupe-findings.py`).
3. Separa: critici e importanti vanno al ciclo di correzione; minori nel registro come `deferred`; quelli in conflitto con il piano vanno a ruling (skill `rulings`).
4. Un revisore che risponde "non verificabile dal diff": verifica con il contesto del piano; se è una lacuna reale, il task entra nel ciclo di correzione.
5. Due revisori in disaccordo sulla stessa riga: ruling con sicurezza > correttezza > prestazioni > stile.
6. Uno strumento deterministico `not_run`: il verdetto lo dichiara; se `project.yaml` lo richiede per quel livello, la wave non passa.

Se `findings.py` o `dedupe-findings.py` non sono disponibili, dichiaralo nel report.

## Script

| Comando | Cosa fa | Codici |
|---|---|---|
| `route-reviewers.py route --diff <pacchetto> [--tags T1,T2]` | `reviewers` (ordinati, con `priority` e regola) e `before` | `ROUTING_INVALID` |
