---
name: contract-first
description: Shared contracts of the Agentic Virtual Team that must exist before parallel work starts - which ones, where they live, how they are versioned and how a change is announced.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# contract-first

## Quando usare questa skill

Dopo l'approvazione dell'architettura e prima del lavoro parallelo, quando `ArchitectureLead` fissa i contratti condivisi; e quando un contratto deve cambiare con una wave in corso.

## Quali contratti servono

Un contratto per ogni punto che più agenti o più wave usano:

- API (percorsi, richieste, risposte, errori);
- modello dati (tabelle, campi, vincoli);
- nomi degli eventi e dei messaggi;
- formati di file;
- tipi condivisi.

Se una wave usa un'interfaccia senza contratto, manca un contratto.

## Dove si scrivono

In `progetto/contratti/`, un file per contratto. Il contratto è la fonte: gli agenti lo leggono, non lo modificano. Se un agente trova che un contratto non permette ciò che il task chiede, chiude con `BLOCKED`.

## Versionamento

Il nome del file porta la versione: `<nome>-vN` (per esempio `ordini-api-v2`). Una modifica incompatibile crea una nuova versione, non riscrive la vecchia. Le wave citano la versione che usano.

## Cambiare un contratto a wave in corso

1. Ruling che motiva il cambio (skill `rulings`).
2. Nuova versione del contratto.
3. Segnala nel `summary` "tramite il manager" agli agenti che lo usano.
4. `ContextKnowledge` pubblica il delta (se non è installato, dichiaralo).
5. Aggiorna le wave che citano la versione superata e ricontrolla.

Non cambiare un contratto già usato da una wave in corso senza ruling e notifica.

## Controllare

```
python "${CLAUDE_PLUGIN_ROOT}/skills/contract-first/scripts/contracts-check.py" --root "${CLAUDE_PROJECT_DIR}" check --waves docs/waves/
```

- `CONTRACT_MISSING`: un'interfaccia usata in una wave non ha un contratto. Scrivilo.
- `CONTRACT_VERSION_MISMATCH`: una wave cita una versione superata. Aggiorna la wave.

Se lo script manca o dà `not_run`, dichiaralo nel report: non è mai un successo.

## Script

| Comando | Cosa fa | Codici |
|---|---|---|
| `contracts-check.py check --waves docs/waves/` | confronta le interfacce delle wave con i contratti | `CONTRACT_MISSING`, `CONTRACT_VERSION_MISMATCH` |
