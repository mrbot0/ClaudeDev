---
name: induction-method
description: Induction method that every Agentic Virtual Team developer applies while writing loops and recursion - invariant, base case, inductive step, termination and complexity - combined with the anti-over-engineering rules; preloaded by all developers and porting agents.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# induction-method

## Quando usare questa skill

Mentre scrivi, per ogni ciclo o ricorsione. La usano tutti gli sviluppatori e gli agenti di porting. Non è una revisione fatta dopo: è il modo in cui scrivi il codice. `InductionAlgorithmic` resta il revisore che controlla poi il tuo ragionamento.

## I cinque punti

Per ogni ciclo o ricorsione che scrivi:

1. **Invariante.** Che cosa resta vero dopo k passi. Esempio: "`seen` contiene esattamente i primi k elementi e nessuna coppia tra loro dà l'obiettivo".
2. **Caso base.** L'invariante vale prima del primo passo. Controlla anche gli input vuoti e quelli di un solo elemento.
3. **Passo induttivo.** Se l'invariante vale dopo k passi, vale dopo k+1.
4. **Terminazione.** Perché il ciclo finisce, e che cosa garantisce l'invariante alla fine.
5. **Complessità.** Tempo e spazio. Se ogni passo riscandisce i precedenti (O(N²)), cerca uno stato portato avanti: un insieme, una mappa, un accumulatore, una finestra scorrevole.

L'induzione prova che il codice è corretto, non che è veloce. Per la velocità guarda il costo di ogni passo.

## Ma senza esagerare

Applica le regole di `overengineering-guardrails`. Se N è piccolo e limitato, la soluzione semplice va bene: scrivi l'invariante e la complessità lo stesso, ma non cambiare il codice per guadagnare tempo che non conta. Non tutti i problemi scendono a O(N): punta al miglior limite noto, non a O(N) per forza.

## I test seguono la prova

I test corrispondono ai punti del ragionamento:

- caso base: input vuoto, un elemento;
- invariante: casi limite che lo mettono alla prova, per esempio i duplicati;
- passo: un caso in cui la risposta cade a metà e uno in cui cade in fondo;
- terminazione: il caso in cui non c'è risposta.

Scrivili con il ciclo di `tdd-cycle`.

## Nel report

Per i task marcati dal `WavePlanner` (cicli, ricorsioni, algoritmi su collezioni) il report contiene, per ogni ciclo o ricorsione:

- `Invariante`;
- `Caso base`;
- `Passo`;
- `Complessità`.

Per gli altri task basta tenerli in mente. Se li scrivi, scrivili in questa forma.

## Controlli

```
python "${CLAUDE_PLUGIN_ROOT}/skills/induction-method/scripts/induction-notes-check.py" --root "${CLAUDE_PROJECT_DIR}" <report.md>
python "${CLAUDE_PLUGIN_ROOT}/skills/overengineering-guardrails/scripts/guardrail-check.py" --root "${CLAUDE_PROJECT_DIR}" check --diff <file.diff>
```

Il primo controlla che il report dei task marcati abbia invariante, caso base, passo e complessità. Il secondo è lo script di `overengineering-guardrails`, riusato qui.

## Script

| Comando | Cosa fa | Codici |
|---|---|---|
| `induction-notes-check.py <report.md>` | nella sezione `## Induzione` (o `## Metodo di induzione`) del report ci sono le etichette `Invariante:`, `Caso base:`, `Passo:` con testo e `Complessità:` con una notazione `O(...)` | `INVARIANT_MISSING` (elenca le etichette mancanti), `COMPLEXITY_MISSING`; senza la sezione, entrambi; `REPORT_NOT_FOUND`, `INPUT_OUTSIDE_ROOT` e `INPUT_UNREADABLE` (`fail`: file fuori dalla radice, anche assoluto, o collegamento) |
| `guardrail-check.py check --diff F [--expected-n N]` | controllo delle quattro regole sul diff | `TOO_MANY_ABSTRACTIONS`, `LOW_GAIN_HIGH_COST`, `CUSTOM_STRUCTURE_STDLIB_AVAILABLE` (avviso) |

Se uno script manca o restituisce `not_run`, dichiaralo nel report: non è mai un successo.
