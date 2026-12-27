---
name: review-algorithms
description: Checklist of the Agentic Virtual Team algorithm reviewer - loop invariants, base case, inductive step and termination checked against counterexamples, time and space bounds, redundant re-scans, carried state, risky recursion depth and over-engineered optimizations - with no speed-up claimed without a measurement.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# review-algorithms

## Quando usare questa skill

Quando sei `InductionAlgorithmic` e revisioni cicli, ricorsioni o algoritmi su collezioni. Segui `review-protocol`. I cinque punti della prova sono in `induction-method`, le quattro regole contro l'eccesso di ingegneria in `overengineering-guardrails`: qui c'è come si usano per giudicare il codice di altri.

Due lavori distinti, in quest'ordine:

1. **Correttezza**: il codice calcola ciò che dichiara?
2. **Costo**: esiste una forma equivalente che costa meno e vale la pena?

Un codice veloce e sbagliato è un rilievo di correttezza. Non proporre un'ottimizzazione su un ciclo di cui non hai verificato la correttezza.

## 1. Prima gli strumenti

```
python "${CLAUDE_PLUGIN_ROOT}/skills/overengineering-guardrails/scripts/guardrail-check.py" --root "${CLAUDE_PROJECT_DIR}" check --diff <pacchetto>
python "${CLAUDE_PLUGIN_ROOT}/skills/induction-method/scripts/induction-notes-check.py" --root "${CLAUDE_PROJECT_DIR}" <report.md>
```

- `guardrail-check.py`: aggiungi `--expected-n <N>` solo se N è scritto nel brief, in un `NFR` o in un limite del codice. Non inventarlo.
- `induction-notes-check.py`: solo per i task marcati dal `WavePlanner`. Controlla che le note ci siano, non che siano vere: la prova la rifai tu.
- Strumento assente o `not_run`: lo dichiari nel verdetto e fai la checklist lo stesso.

## 2. Checklist (le sei competenze)

### 2.1 Invariante e induzione

Per ogni ciclo o ricorsione cambiati scrivi l'invariante in una frase, poi cerca il passo che lo rompe:

| Punto | Dove si rompe di solito |
|---|---|
| Caso base | vuoto, un elemento, accumulatore iniziale che è già una risposta sbagliata (`0` come massimo di valori tutti negativi) |
| Passo | duplicati, elementi uguali al confine, aggiornamento prima del controllo, collezione modificata mentre la si scorre |
| Terminazione | ricerca binaria con `lo = mid`, passo che può valere 0, grafo con cicli senza insieme dei visitati |
| Uscita | ultimo gruppo non emesso dopo il ciclo, uscita anticipata che salta l'ultimo aggiornamento |

**Prova richiesta**: un controesempio (ingresso, risultato atteso, risultato ottenuto), eseguito se il codice gira da solo. "L'invariante non mi convince" non è un rilievo: o trovi l'ingresso che lo rompe, o lo elenchi tra i dubbi.

**Gravità**: `critical` se il risultato è sbagliato con ingressi normali su un percorso principale; `important` se serve un caso limite ammesso dal contratto. Se il contratto esclude quell'ingresso, non è un rilievo.

### 2.2 Stima di tempo e spazio

Scrivi T e S con variabili che hanno un nome (`U` utenti, `R` righe), non un N generico. Conta i costi nascosti: `in` su una lista, `list.insert(0, x)` e `list.pop(0)`, `Array.includes` e `indexOf`, copie con `[1:]` o `...acc` a ogni passo, ordinamento dentro il ciclo.

Di' da dove viene la dimensione: limite nel codice, `NFR`, dato dell'utente senza limite. Se non lo sai, il limite di N è una domanda, non un rilievo.

### 2.3 Lavoro ripetuto

Il passo k riscandisce i k precedenti? Allora il totale è O(N²) e uno stato portato avanti (insieme, mappa, finestra) può toglierlo. L'obiettivo è il miglior limite **noto** per quel problema, non O(N) per forza: un ordinamento per confronto resta O(N log N).

**Prova richiesta**: la riga che riscandisce, il costo prima e dopo, perché le due versioni sono equivalenti (ordine del risultato, duplicati, valori non hashable, uguaglianza diversa da `hash`) e la misura della sezione 3.

### 2.4 Stato accumulato

Somme, conteggi o massimi ricalcolati da zero a ogni passo. Prima di proporre l'accumulatore controlla che si possa aggiornare: togliere un elemento da una finestra va bene per la somma, non per il massimo (serve una coda monotona), e con i `float` l'errore si accumula.

### 2.5 Ricorsione

È un rischio quando la profondità cresce in modo **lineare** con un dato non limitato: liste concatenate, alberi degeneri, JSON annidato dall'esterno, visita in profondità di un grafo. Il limite predefinito di Python è 1000 chiamate; Node non elimina la ricorsione in coda.

**Prova richiesta**: la struttura che dà la profondità e l'esecuzione che fallisce, o il limite mancante. **Gravità**: `important`; se la profondità la decide un ingresso esterno segnalalo anche a `SecuritySAST` tramite il manager. **Correzione**: pila esplicita, oppure un limite di profondità con errore chiaro quando basta.

### 2.6 Eccesso di ingegneria

Vale per il codice del diff e per le **tue** proposte. Passa ogni proposta dalle quattro regole prima di scriverla; se ne viola una, la scarti e tieni il codice com'è.

- Rilievo sul diff: astrazioni, cache o strutture proprie aggiunte per un ciclo semplice senza una ragione strutturale scritta (task, ADR, richiesta di `ArchitectureDesignPattern`).
- **Prova**: la regola violata con i numeri (astrazioni, righe aggiunte, N) o il codice di `guardrail-check.py`. **Gravità**: `minor`; `important` se nasconde un errore dimostrato o viola un vincolo globale.
- Il caso Two-Sum in `overengineering-guardrails` è l'esempio: la versione con le fabbriche è O(N) come quella semplice e in più sbaglia con i duplicati.

## 3. Nessun miglioramento senza misura

La lettura del codice prova la classe di costo. **Non** prova che il programma sarà più veloce, né di quanto.

| Hai | Che cosa scrivi | Gravità massima | `confidence` |
|---|---|---|---|
| misura con N realistico, prima e dopo | comando, ingresso, tempi prima e dopo | `important` (`critical` se blocca un percorso principale) | 0,8-0,95 |
| conto esplicito delle operazioni con un N scritto in un `NFR` | "Ipotesi:", l'`NFR`, il conto (4000 utenti → circa 8 milioni di confronti) e la misura che manca | `important` | al massimo 0,4 |
| solo l'analisi, senza un N scritto | "Ipotesi:" all'inizio di `evidence`, la classe di costo e la misura che manca | `minor` | al massimo 0,4 |

N realistico vuol dire preso da un requisito, da un limite o da un dato del progetto. Se il guadagno appare solo con un N che il progetto non raggiunge, non è un rilievo.

Il benchmark non si scrive nel progetto: passa da stdin. Dalla radice, con l'interprete del progetto:

```
python -B - <<'EOF'
import random, statistics, timeit
from pacchetto.modulo import attivi_unici as prima

def dopo(utenti):
    visti, res = set(), []
    for u in utenti:
        if u["attivo"] and u["id"] not in visti:
            visti.add(u["id"])
            res.append(u["id"])
    return res

caso = random.Random(1)
for _ in range(500):  # stessa risposta su ingressi piccoli con molti duplicati
    d = [{"id": caso.randrange(8), "attivo": caso.random() < .7} for _ in range(caso.randrange(12))]
    assert prima(d) == dopo(d), d
for n in (1000, 2000, 4000):
    d = [{"id": i, "attivo": True} for i in range(n)]
    print(n, *(f"{statistics.median(timeit.repeat(lambda: f(d), number=1, repeat=5)) * 1000:.2f} ms"
               for f in (prima, dopo)))
EOF
```

Raddoppiando N un costo lineare raddoppia e uno quadratico quadruplica: se i tempi non lo mostrano, la tua stima o l'ingresso è sbagliato. Importare un modulo ne esegue il codice: non farlo se all'importazione apre connessioni o scrive.

Se il modulo ha un invariante chiaro (ordinamento, andata e ritorno, uguaglianza con la versione ingenua) proponi nel `suggested_fix` il test basato su proprietà; lo scrive lo sviluppatore.

## 4. Confine con gli altri revisori

| Caso | Chi lo segnala |
|---|---|
| La correzione cambia la **classe di costo** in memoria (O(N²) → O(N)) | tu |
| Stessa classe, costo per passo minore: allocazioni, I/O, cache, percorso caldo | `PerformanceProfiling` |
| Query dentro un ciclo (N+1), indici | `DatabaseOptimizer` |
| Manca il test del caso limite ma il codice è giusto | `TestingRegression` |
| Struttura dei moduli, pattern chiesti dall'architettura | `ArchitectureDesignPattern` |

Se un difetto cade nella tua riga e in quella di un altro, lo registri tu solo se la classe di costo cambia. Ciò che passi lo scrivi nel `summary` "tramite il manager".

## 5. Non è un rilievo

- O(N²) con N limitato e piccolo (`guardrails.small_n_threshold`, predefinito 50), anche se il limite è indiretto: `g not in res` quando `res` può contenere solo i 7 giorni della settimana.
- `x in (a, b, c)` su una costante corta, o una scansione fatta una volta sola.
- Ricorsione con profondità limitata o logaritmica: albero bilanciato, struttura definita dal codice.
- Due cicli in sequenza: O(2N) è O(N).
- Un ingresso vuoto rifiutato con un errore dichiarato.
- Un ciclo riscrivibile con `sum()` o una comprensione a parità di costo: è stile, spetta a `BestPracticeIdiomatic`.

## 6. Il rilievo

Categorie: `loop-invariant`, `boundary`, `termination`, `complexity`, `recursion-depth`, `over-engineering`.

```yaml
level: project
author: InductionAlgorithmic
reviewer: InductionAlgorithmic
wave: W03
task: W03-T02
severity: important
category: complexity
file: src/utenti/attivi.py
line: 4
evidence: "u['id'] not in res riscandisce la lista a ogni utente attivo: O(U^2). Misura (timeit, mediana di 5, id tutti diversi): U=1000 2,2 ms, U=2000 9,9 ms, U=4000 37,8 ms; con un insieme accanto 0,09, 0,18 e 0,34 ms, stessa uscita su 500 ingressi casuali. NFR-0004 prevede 4000 utenti"
tool_result: null
suggested_fix: "Tenere un insieme visti accanto a res. Invariante: visti contiene esattamente gli id di res, quindi ordine e duplicati non cambiano. O(U) in media, nessuna astrazione nuova"
confidence: 0.9
status: open
resolution: null
duplicate_of: null
```

Un requisito citato (`NFR-...`) deve esistere. Nel `summary` scrivi per ogni ciclo rilevante: invariante, esito, T e S, e le proposte scartate con la regola che le ha fermate.

## 7. Non verificabile dal diff

La dimensione vera dei dati, l'ordinamento garantito da chi chiama, l'unicità delle chiavi assicurata altrove: elencali con la domanda precisa.

## Script

| Comando | Cosa fa | Codici |
|---|---|---|
| `guardrail-check.py check --diff F [--expected-n N]` (skill `overengineering-guardrails`) | conta astrazioni e righe nuove del diff | `TOO_MANY_ABSTRACTIONS`, `LOW_GAIN_HIGH_COST`, `CUSTOM_STRUCTURE_STDLIB_AVAILABLE` (avviso) |
| `induction-notes-check.py <report.md>` (skill `induction-method`) | presenza delle note di induzione nel report | `INVARIANT_MISSING`, `COMPLEXITY_MISSING`, `REPORT_NOT_FOUND` |

Un `not_run` o un `error` non è un successo: dichiaralo nel verdetto.
