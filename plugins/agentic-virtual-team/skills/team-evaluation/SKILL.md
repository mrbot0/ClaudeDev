---
name: team-evaluation
description: Measures Agentic Virtual Team agent and model performance from wave ledgers and the scheduler (first-pass success, fix rounds, false positives, escaped defects, cost, duration, model-choice accuracy), attributes escaped defects to the agent who should have caught them, and flags anomalies for lessons learned.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# team-evaluation

## Quando usare questa skill

A fine di wave e di flusso (bassa priorità). La usa `TeamEvaluator`. Misuri; non giudichi a sentimento e non modifichi parametri. La ricalibrazione (skill `calibration`) non è ancora disponibile nel nucleo: la prevede la fase 2.

Un risultato degli script prevale sulla tua opinione. Se uno script manca o dà `not_run`, la metrica non è calcolata: dichiaralo, non stimarla.

## Metriche

| Metrica | Definizione |
|---|---|
| Successo al primo giro | task con revisione pulita al primo passaggio / task completati |
| Giri medi di correzione | per agente e per modello |
| Falsi positivi | rilievi respinti o parcheggiati come errore del revisore / rilievi del revisore |
| Difetti sfuggiti | difetti trovati in wave successive, staging o incidenti, attribuiti all'agente che doveva vederli |
| Costo per task | token per task, per agente e per modello |
| Durata | dalla partenza alla chiusura del task |
| Accuratezza della scelta del modello | percentuale di task che hanno richiesto escalation dopo la scelta iniziale |

I dati vengono dai registri delle wave, dallo scheduler, dalle voci `MSEL`, dai rilievi, dai difetti sfuggiti e dal budget.

## Calcolare le metriche

```
python "${CLAUDE_PLUGIN_ROOT}/skills/team-evaluation/scripts/metrics.py" --root "${CLAUDE_PROJECT_DIR}" --wave <W> --flow <F>
```

I due filtri sono facoltativi. Senza filtri copre tutto il periodo disponibile. Riporta nel report i valori che ricevi, con il periodo e il numero di osservazioni: pochi dati non fanno una tendenza, dillo.

## Attribuire i difetti sfuggiti

Un difetto sfuggito va attribuito all'agente che avrebbe dovuto vederlo, incrociando tipo di file, tabella dei revisori e revisioni effettuate. Parti da un file con i difetti:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/team-evaluation/scripts/attribute-escapes.py" --root "${CLAUDE_PROJECT_DIR}" --defects <difetti.json>
```

Regole di attribuzione:

1. Se il file era nell'ambito di un revisore previsto dalla tabella dei revisori e questi non l'ha visto: l'attribuzione è al revisore.
2. Se nessun revisore era previsto per quel tipo di file: l'attribuzione è alla tabella dei revisori (un buco di copertura), non a un agente.
3. Se la revisione prevista non risulta fatta, dichiaralo e non attribuire il difetto all'agente: segnala il salto al manager.

`UNATTRIBUTED` significa difetto senza agente responsabile chiaro: non forzare un nome. Riportalo così com'è e lascia la decisione al manager.

## Soglie di anomalia

Un'anomalia è una metrica fuori dalla soglia configurata (parametri di calibrazione, soglie di anomalia). Per ogni anomalia:

1. riporta agente o modello, metrica, valore, soglia e periodo;
2. passala a `LessonsLearned` con il segnale `evaluator_anomaly`, tramite il manager;
3. non proporre tu cambi ai parametri protetti né applicare modifiche.

Non inventare soglie: se non sono configurate, dichiaralo e riporta solo i valori.

## Scrivere

Non hai lo strumento `Write`: scrivi solo tramite gli script. Il report finale lo restituisci nel contratto di stato.

## Script

| Script | Comando | Cosa fa | Codici |
|---|---|---|---|
| `metrics.py` | `[--wave W] [--flow F]` | calcola le metriche dai registri e dallo scheduler | n/d |
| `attribute-escapes.py` | `--defects F` | attribuisce i difetti sfuggiti | `UNATTRIBUTED` (difetto senza agente responsabile chiaro) |

Gli script possono non essere ancora disponibili (sono in consegna nel piano 1C-2). Se uno manca o restituisce `not_run`, dichiara nel report quali metriche non sono state calcolate: non è mai un successo.
