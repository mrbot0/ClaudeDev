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

I due filtri sono facoltativi. Senza filtri copre tutto il periodo disponibile. `--flow F` richiede che `stato/flusso.json` sia del flusso `F` (altrimenti `fail` con `FLOW_MISMATCH`) e conta solo gli eventi dalla sua registrazione. Riporta nel report i valori che ricevi, con il periodo e il numero di osservazioni: pochi dati non fanno una tendenza, dillo.

Uscita: `by_agent`, `by_model` e `tasks` (task con evento `start` nel periodo). L'agente e il modello di un task vengono dal suo primo evento `start`. Per ogni agente e modello:

| Chiave | Come è calcolata |
|---|---|
| `tasks` | task iniziati |
| `first_pass` | task con `complete` e nessun `fix-round` / task con `complete` |
| `avg_fix_rounds` | eventi `fix-round` / task iniziati |
| `escalation_rate` | task con almeno un `escalate` / task iniziati |
| `duration_s` | media, sui task completati, dei secondi tra il primo `start` e il primo `complete` |
| `tokens`, `tokens_per_task` | token di `budget.json` (stesso periodo) e token / task iniziati |
| `escaped` | difetti di `stato/difetti-attribuiti.json` attribuiti all'agente (è il `developer` o uno dei `reviewers`; nelle voci scritte a mano vale anche `agent`) o, per modello, al modello del task dello sviluppatore |
| `findings`, `false_positive_rate` | solo per agente: rilievi del revisore e (rilievi `rejected` + `parked` con "errore del revisore" nella `resolution`) / rilievi del revisore |

Denominatore zero: `first_pass`, `avg_fix_rounds`, `escalation_rate`, `duration_s` e `tokens_per_task` valgono `null` (nessun dato, non zero); `false_positive_rate` vale `0.0` se il revisore non ha rilievi. Un `null` significa "non misurabile": non trattarlo come 0.

`NO_ESCAPE_DATA` (`warning`): manca `stato/difetti-attribuiti.json`, quindi `escaped` vale 0 senza che il dato sia stato misurato. Il file è una lista di attribuzioni nella forma dell'uscita di `attribute-escapes.py` (`[{"defect", "task", "developer", "reviewers"}]`, oppure `{"attributions": [...]}`); lo scrive `attribute-escapes.py --record`. Un file non leggibile dà `fail` con `INPUT_INVALID`. `MSEL_NOT_FOUND` (`warning`): un `start` cita una scelta del modello che non esiste.

## Attribuire i difetti sfuggiti

Un difetto sfuggito va attribuito all'agente che avrebbe dovuto vederlo, incrociando tipo di file, tabella dei revisori e revisioni effettuate. Parti da un file JSON con i difetti, una lista di `{"id", "description", "found_in", "files": [...]}` (`files` sono percorsi relativi alla radice del progetto). File assente o JSON non valido: `fail` con `INPUT_INVALID`. Per ogni difetto lo script prende il task più recente nei registri il cui `start` ha tra i `files=` uno dei file del difetto (lo sviluppatore) e applica la tabella dei revisori a quei file. Uscita: `attributions: [{"defect", "task", "developer", "reviewers"}]`.

```
python "${CLAUDE_PLUGIN_ROOT}/skills/team-evaluation/scripts/attribute-escapes.py" --root "${CLAUDE_PROJECT_DIR}" --defects <difetti.json> --record
```

Con `--record` le attribuzioni si registrano in `stato/difetti-attribuiti.json` (campo `recorded` dell'uscita), da cui le legge `metrics.py`: un difetto già registrato si sostituisce, gli altri restano. Senza `--record` lo script non scrive nulla. Registra prima di calcolare le metriche.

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
| `metrics.py` | `[--wave W] [--flow F]` | calcola le metriche dai registri, dai rilievi e dal budget | `NO_ESCAPE_DATA`, `FLOW_MISMATCH`, `INPUT_INVALID`, `MSEL_NOT_FOUND` |
| `attribute-escapes.py` | `--defects F [--record]` | attribuisce i difetti sfuggiti e, con `--record`, li registra per `metrics.py` | `UNATTRIBUTED` (difetto senza agente responsabile chiaro), `INPUT_INVALID` |

Se uno script restituisce `not_run`, dichiara nel report quali metriche non sono state calcolate: non è mai un successo.
