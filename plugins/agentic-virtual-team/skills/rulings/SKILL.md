---
name: rulings
description: How to decide a conflict or ambiguity in the Agentic Virtual Team without stalling the team, record the ruling, and recognise the four cases that require asking the user.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# rulings

## Quando usare questa skill

Quando due agenti o due responsabili sono in conflitto, quando il piano è ambiguo o sbagliato, quando un rilievo contraddice il piano, quando un agente dell'elenco di un flusso non è installato. Decidi e vai avanti: un conflitto non deve fermare la squadra.

## Priorità

Sicurezza > correttezza > prestazioni > stile. Vince la voce più alta. A parità, la correzione minima che non cambia i requisiti.

## Le quattro situazioni in cui chiedi all'utente

Fermati a chiedere solo se:

1. l'azione è **irreversibile** (cancellazione di dati, migrazione senza ritorno);
2. è una questione di **sicurezza**;
3. ha **effetto fuori dal progetto** (rilascio, pubblicazione, invio);
4. non c'è **nessuna strada percorribile senza indovinare**.

Se il conflitto riguarda un requisito approvato, chiedi sempre (skill `user-checkpoint`). In tutti gli altri casi decidi tu.

## Formato del ruling (`RUL`)

Scrivi un file YAML con i campi comuni di una decisione, più:

```yaml
type: ruling
conflict: "SecuritySAST chiede validazione lato server, FrontendEngineer la vuole solo lato client"
priority_rule: sicurezza > correttezza > prestazioni > stile
ruling: validazione su entrambi i lati, quella lato server è vincolante
cost_if_wrong: "un giro di revisione in più sul modulo moduli"
```

Il file completo che passi allo script ha tutti i campi obbligatori di un ruling (l'ID `RUL-nnnn` lo assegna lo script; `schema_version`, `level` e `created` se mancano li aggiunge lui):

```yaml
schema_version: 1
type: ruling
level: project
author: EngineeringManager
created: 2026-10-18T10:30:00+02:00
status: active
subject: salto:contesto:DocumentIngestion
conflict: "Il flusso prevede DocumentIngestion, ma l'utente non ha consegnato documenti"
priority_rule: correttezza (il flusso prosegue senza inventare materiale)
ruling: passo saltato e dichiarato all'utente; il contesto viene dalle sue risposte e dal codice
cost_if_wrong: "un vincolo scritto in un documento non consegnato resta ignoto"
impact: low
reversible: true
```

Campi obbligatori: `subject`, `conflict`, `ruling`, `cost_if_wrong`, `impact` (`high`, `medium` o `low`), `reversible` (vero/falso), più `author` e `status`. Per un passo saltato il `subject` è sempre `salto:<fase>:<agente>`. Nel flusso `port` un ruling non chiude un modulo senza prova di equivalenza: serve il sì dell'utente alla riga `skip equivalence: <modulo>`.

`cost_if_wrong` è obbligatorio: dice che cosa si perde se la scelta è sbagliata. Registra il ruling:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/team-protocol/scripts/memory.py" --root "${CLAUDE_PROJECT_DIR}" decision-add --type ruling --file <ruling.yaml>
```

Senza file temporaneo, con un here-document (`--file -` legge da stdin):

```
python "${CLAUDE_PLUGIN_ROOT}/skills/team-protocol/scripts/memory.py" --root "${CLAUDE_PROJECT_DIR}" decision-add --type ruling --file - <<'EOF'
author: EngineeringManager
status: active
subject: salto:contesto:DocumentIngestion
conflict: "Il flusso prevede DocumentIngestion, ma l'utente non ha consegnato documenti"
priority_rule: correttezza
ruling: passo saltato e dichiarato all'utente
cost_if_wrong: "un vincolo scritto in un documento non consegnato resta ignoto"
impact: low
reversible: true
EOF
```

Lo script assegna l'ID `RUL-nnnn` e lo restituisce. Se dà `SCHEMA_INVALID` o `EVIDENCE_MISSING`, correggi il file. Cita l'ID nel brief dell'agente che deve applicarlo e nel report.

## Esempi

- **Conflitto tra revisori** sulla stessa riga: vale la priorità. Esempio sopra: sicurezza batte comodità del client.
- **Piano sbagliato** (interfaccia impossibile): ruling sulla correzione minima, aggiornamento del file della wave, nuova validazione, annuncio nel `summary` "tramite il manager". Il task riparte con il ruling nel brief.
- **Rilievo che contraddice il piano**: se il piano è la fonte approvata, il rilievo si parcheggia con ruling; se il rilievo mostra un errore reale del piano, ruling sulla correzione.
- **Agente non installato** in un flusso (marcato "(non nel nucleo)" nella pagina del flusso): salta il passo e registra il ruling con `subject: salto:<fase>:<agente>`, come nell'esempio sopra.

## Regola

Ogni ruling è registrato. Un ruling non registrato è una decisione presa di nascosto, e l'audit lo segnala (`UNRECORDED_RULING`).

## Script

Nessuno proprio: usa `memory.py decision-add --type ruling` della skill `team-protocol`.

| Comando | Cosa fa | Codici |
|---|---|---|
| `memory.py decision-add --type ruling --file F` | registra il ruling e restituisce `RUL-nnnn` | `SCHEMA_INVALID`, `EVIDENCE_MISSING` |
