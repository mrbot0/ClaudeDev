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

## Come una wave cita un contratto

Ogni interfaccia che una wave riceve da un'altra la cita alla fine della riga con la forma `[contratto: <nome>-vN]` (per esempio `[contratto: auth-v2]`). La citazione è obbligatoria:

- su ogni voce di "Riceve dalle wave precedenti";
- su ogni voce "Usa:" di un task il cui produttore `Wnn-Tnn` (con o senza parentesi, per esempio `da W01-T03`) è in un'altra wave.

Una voce "Usa:" il cui produttore è nella stessa wave non ha bisogno di contratto. Un file `progetto/contratti/<nome>-vN.*` deve esistere per ogni citazione.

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

- `CONTRACT_MISSING`: un'interfaccia di un'altra wave non ha la citazione, oppure il contratto citato non esiste. Scrivilo o aggiungi la citazione.
- `CONTRACT_VERSION_MISMATCH`: una wave cita una versione superata. Aggiorna la wave.

- `NO_WAVES` (`not_run`): la cartella indicata non contiene file `wave-*.md`.
- `WAVE_INVALID`: un file di wave non si legge. Correggilo.

Se lo script manca o dà `not_run`, dichiaralo nel report: non è mai un successo.

## Script

| Comando | Cosa fa | Codici |
|---|---|---|
| `contracts-check.py check --waves docs/waves/` | confronta le interfacce delle wave con i contratti | `CONTRACT_MISSING`, `CONTRACT_VERSION_MISMATCH`, `NO_WAVES`, `WAVE_INVALID` |
