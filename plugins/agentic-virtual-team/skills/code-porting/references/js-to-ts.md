# Da JavaScript a TypeScript

I casi di prova in JavaScript, e la riga sui campi di classe, sono stati eseguiti con Node 24, che toglie i tipi senza controllarli. Il controllo dei tipi (`tsc`) **non è stato eseguito**.

TypeScript non cambia i valori durante l'esecuzione. Il comportamento cambia per tre vie: la configurazione del compilatore, il passaggio ai moduli ES, e le "correzioni" fatte per zittire un errore di tipo.

## Differenze che cambiano il comportamento

| Differenza | Prima | Dopo | Caso di prova |
|---|---|---|---|
| Campo di classe dichiarato | il campo assegnato dal costruttore della base resta | `x: number;` nella sottoclasse lo riporta a `undefined` con `useDefineForClassFields` (predefinito da `ES2022`); usa `declare x: number` | base che chiama `init()`, sottoclasse che lo ridefinisce |
| Modulo ES | `this` esterno, variabili non dichiarate | modalità rigorosa: `this` è `undefined`, l'assegnazione dà errore | funzione chiamata senza oggetto |
| `require` → `import` | si carica quando il codice ci passa | si carica prima di tutto, nell'ordine dei moduli | modulo con effetti, `require` dentro un `if` |
| `module.exports = f` | `const f = require()` | `import f from` funziona solo con `esModuleInterop`; `import * as f` non si può chiamare | ogni dipendenza CommonJS |
| `\|\|` → `??` | `0 \|\| 5` = 5 | `0 ?? 5` = 0 | `0`, `""`, `false`, `NaN` |
| `==` → `===` | `null == undefined`, `"1" == 1` sono veri | falsi | numero arrivato come testo, valore assente |
| Valore predefinito | `f(undefined)` lo usa, `f(null)` no | uguale: `x?: T` non accetta `null` | `null` esplicito |
| `any` → tipo dichiarato | nessun controllo | nessun controllo: `JSON.parse(t) as X` è una promessa. `{"id":"7"}` con `id: number` e `id + 1` dà `"71"` | risposta con un tipo sbagliato |
| `enum` | oggetto o costanti | un `enum` numerico contiene anche i nomi inversi: `Object.keys` ne dà il doppio | cicli sulle chiavi, JSON |
| Bersaglio di compilazione | il codice gira com'è | un bersaglio vecchio riscrive `async`, `class`, cicli | versione più vecchia supportata |

## Errori di tipo che indicano un bug

Il compilatore ne troverà. **Non correggerli mentre porti**: conserva il comportamento, scrivi il test che lo fissa e segnalalo.

| Errore | Sbagliato | Giusto |
|---|---|---|
| "può essere `undefined`" | `x!`, o `x ?? 0` che cambia il risultato | lo stesso esito di prima, scritto per esteso, con un test |
| confronto sempre falso | togliere il ramo | tenerlo e segnalarlo |
| argomento in più | toglierlo dalla chiamata | prima guarda se la funzione legge `arguments` |
| `sort()` su numeri | aggiungere `(a, b) => a - b` | `[10, 9, 1].sort()` dà `[1, 10, 9]`: è il comportamento attuale, si segnala |

## Ordine del lavoro

1. **Copia il sorgente JavaScript in una cartella congelata** (per esempio `legacy/`), tramite il manager. È il termine di paragone di `port-map.py` e dell'equivalenza: non si modifica più. Il lavoro si fa nella cartella di destinazione, mai sul posto.
2. Nella destinazione, `allowJs: true` e `checkJs: false`: il progetto compila senza modifiche.
3. Un file alla volta, dalle foglie: è l'ordine di `module-order.py` sulla cartella congelata. Rinomina nella destinazione, tipi ai confini, test.
4. `strict: true` dall'inizio per i file `.ts`. Aggiungerlo dopo vuol dire rifare il lavoro.
5. `any` ammesso solo con un commento che dice perché. Ai confini `unknown` più un controllo vero durante l'esecuzione, se il sorgente lo aveva o se l'utente lo approva: un controllo nuovo rifiuta ingressi che prima passavano.
6. Rinomina e tipi in commit separati, così la storia del file resta leggibile.

## Idiomi della destinazione

- Unione di letterali (`"aperto" | "chiuso"`) invece di `enum`: nessun codice generato.
- Unione con un campo che distingue i casi, invece di tanti campi facoltativi.
- `interface` per la forma degli oggetti; classi solo dove c'erano classi.
- `catch (e)`: con `strict` `e` è `unknown`. Conserva ciò che il codice faceva con valori che non sono `Error`.
- Le firme esportate hanno il tipo di ritorno scritto.

## Strumenti

- `npx tsc --noEmit` e i test del progetto.
- `port-map.py` legge i due linguaggi. Export che non sa leggere (`module.exports = require(...)`, oggetti con `...`, funzioni anonime) danno `EXPORT_NOT_READ`: controlla quei nomi a mano.
- `api-surface-diff.py` non confronta firme JavaScript: solo il contratto OpenAPI, se c'è.
