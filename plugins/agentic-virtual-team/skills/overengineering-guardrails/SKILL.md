---
name: overengineering-guardrails
description: The four anti-over-engineering rules of Agentic Virtual Team for any optimization or abstraction proposal - size threshold, abstraction penalty, readability-to-performance ratio, standard library primacy - with a deterministic diff check.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# overengineering-guardrails

## Quando usare questa skill

Quando proponi o scrivi un'ottimizzazione, una nuova astrazione o un design pattern, e quando revisioni una proposta di altri. La usano `InductionAlgorithmic`, `ArchitectureDesignPattern`, `ArchitectureModeling`, `WavePlanner`, gli sviluppatori e `RefactoringSynthesizer`.

## Le quattro regole

1. **Soglia di dimensione.** Se N è limitato e piccolo (soglia predefinita: N < 50, configurabile), preferisci l'implementazione semplice O(N²) a una più complessa O(N) quando è più leggibile e alloca meno.
2. **Penalità di astrazione.** Non introdurre design pattern (Visitor, Strategy, Abstract Factory e simili) per ottimizzare un ciclo semplice, a meno che `ArchitectureDesignPattern` non li chieda per ragioni strutturali.
3. **Rapporto leggibilità/prestazioni.** Un'ottimizzazione con un guadagno piccolo (misurato o stimato sotto il 5%) che raddoppia le righe di codice o aggiunge 3 o più livelli di interfaccia è **Over-Engineered**: si respinge.
4. **Primato della libreria standard.** Preferisci i costrutti del linguaggio, le collezioni standard e le funzioni di libreria a strutture dati scritte a mano.

## Come applicarle

Prima di proporre una modifica rispondi a queste domande, in ordine:

1. Quanto vale N davvero? È limitato? (regola 1)
2. Quante classi, interfacce o funzioni nuove aggiungo? Servono a questo ciclo o a una ragione strutturale scritta da qualcuno? (regola 2)
3. Quanto guadagno ottengo e quante righe in più pago? (regola 3)
4. Esiste già nella libreria standard? (regola 4)

Se una risposta fa pendere verso la soluzione semplice, scegli la semplice e dì in una riga perché.

## Esempi

- **Giusto**: un ciclo con un insieme (`set`) per cercare un complemento, in una funzione, con un commento sul costo.
- **Sbagliato**: una classe astratta, un generico, una fabbrica annidata e un contesto per fare la stessa ricerca. Il costo resta O(N): le astrazioni non danno nessun guadagno e nascondono errori.
- **Giusto**: il doppio ciclo O(N²) su una lista di al più 20 elementi, perché è la versione più chiara.

Il caso di studio completo (tre versioni dello stesso problema e perché vince la terza) è in `references/two-sum.md`.

## Quando un pattern è giustificato

Un pattern è giustificato quando risolve un problema di struttura che hai davvero: più varianti dello stesso comportamento già presenti, un confine da isolare, un'interfaccia che un altro modulo deve poter sostituire. Deve esserci scritto nel task, in un ADR o in una richiesta di `ArchitectureDesignPattern`. "Potrebbe servire un giorno" non è una ragione.

## Controllo del diff

```
python "${CLAUDE_PLUGIN_ROOT}/skills/overengineering-guardrails/scripts/guardrail-check.py" --root "${CLAUDE_PROJECT_DIR}" check --diff <file.diff> --expected-n <N>
```

`--expected-n` è facoltativo: indica la dimensione attesa dell'input per la regola 1.

## Script

| Comando | Cosa fa | Codici |
|---|---|---|
| `guardrail-check.py check --diff F [--expected-n N]` | conta le nuove astrazioni e le righe aggiunte nel diff e le confronta con le soglie del progetto | `TOO_MANY_ABSTRACTIONS`, `LOW_GAIN_HIGH_COST`, `CUSTOM_STRUCTURE_STDLIB_AVAILABLE` (avviso), `DIFF_NOT_FOUND`, `INPUT_OUTSIDE_ROOT` e `INPUT_UNREADABLE` (`fail`: file fuori dalla radice, anche assoluto, o collegamento) |

- `TOO_MANY_ABSTRACTIONS`: oltre `guardrails.max_new_abstractions` nuove astrazioni nelle righe aggiunte: una `class` il cui nome finisce in `Base`, `Abstract`, `Interface`, `Factory`, `Strategy`, `Provider`, `Manager` o `Adapter`, o che eredita da `ABC` o `Protocol`; un `interface` o una `abstract class` (TypeScript, Java, C#).
- `LOW_GAIN_HIGH_COST`: con `--expected-n` sotto `guardrails.small_n_threshold`, il diff aggiunge una cache o una memoizzazione (`lru_cache`, `@cache`, `memo`) o una struttura dati propria e le righe aggiunte sono almeno il doppio di quelle tolte. Senza `--expected-n` la regola non si applica.
- `CUSTOM_STRUCTURE_STDLIB_AVAILABLE`: avviso, una classe nuova chiamata `LinkedList`, `Stack`, `Queue`, `Deque`, `PriorityQueue`, `Heap`, `LRUCache`, `OrderedSet` o `Counter`: il messaggio nomina la struttura standard da usare (`collections.deque`, `heapq`, `functools.lru_cache`, ...).

L'ingresso è un diff unificato o un pacchetto di revisione; i file binari si ignorano. L'uscita ha anche `abstractions`, `added_lines` e `removed_lines`. Un parametro non valido è `error` `PARAMETER_INVALID`.

Se lo script manca o restituisce `not_run`, applica le quattro regole a mano e dichiaralo nel report: non è mai un successo.

## Riferimenti

- `references/two-sum.md`: il caso di studio Two-Sum.
