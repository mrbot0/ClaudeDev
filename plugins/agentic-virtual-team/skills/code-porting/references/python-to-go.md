# Da Python a Go

Il lato Python dei casi di prova è stato eseguito con Python 3.12. Il lato Go è scritto dalla documentazione e **non è stato eseguito**: prova ogni riga che riguarda il tuo modulo con la versione di Go del progetto.

## Differenze che cambiano il comportamento

| Differenza | Python | Go | Caso di prova |
|---|---|---|---|
| Divisione e resto di negativi | `-7 // 2` = -4, `-7 % 3` = 2 | tronca verso zero: -3 e -1 | `f(-7)`, divisore 2 e 3 |
| Interi | senza limite | `int64` va a capo in silenzio | `2**63 - 1` più 1 |
| `round` | al pari: `round(2.5)` = 2 | `math.Round` allontana da zero: 3; il pari è `math.RoundToEven` | 2.5, 3.5, -2.5 |
| Lunghezza e indici | caratteri: `len("è")` = 1 | byte: `len("è")` = 2; usa `[]rune` o `utf8.RuneCountInString` | testo con accenti ed emoji |
| Indici negativi | `s[-1]` è l'ultimo | non esistono: errore o panic | ultimo elemento, lista vuota |
| Porzioni fuori misura | `"abc"[5:9]` = `""` | panic | porzione oltre la fine |
| Porzioni di lista | copia | stessa memoria: `append` può scrivere nell'originale | modifica la porzione, rileggi l'originale |
| Dizionari | ordine di inserimento | ordine casuale a ogni ciclo | uscita con 3 o più chiavi, eseguita più volte |
| Chiave assente | `KeyError` | valore zero del tipo: serve `v, ok := m[k]` | chiave che non c'è |
| Assenza | `None` distinto da `0` e `""` | il valore zero li confonde: puntatore o `sql.Null*` | campo assente, nullo, zero |
| Errori | l'eccezione interrompe | l'errore ignorato lascia proseguire | ingresso non valido a metà di un ciclo |
| Testo in numero | `int(" 5 ")` = 5, `int("1_000")` = 1000 | `strconv.Atoi` dà errore per entrambi | spazi, trattini bassi, segno `+` |
| Divisione di testo | `s.split()` toglie i vuoti | `strings.Split(s, " ")` li tiene: usa `strings.Fields` | `"  a  b "` |
| Ordinamento | stabile | `sort.Slice` non lo è: `sort.SliceStable` | due voci con la stessa chiave |
| Decimali | `Decimal` | non c'è nella libreria standard: interi in centesimi o `math/big` | 0.1 + 0.2, 2.675 a due cifre |
| Data senza fuso | `datetime` ingenuo | `time.Parse` senza fuso dà UTC | ora locale a cavallo del cambio d'ora |
| Argomento predefinito mutabile | condiviso tra le chiamate | non esiste | due chiamate di fila senza l'argomento |

## JSON

| Differenza | Python `json.dumps` | Go `json.Marshal` |
|---|---|---|
| Spazi | `{"b": 1}` | `{"b":1}` |
| Ordine delle chiavi | di inserimento | `map` in ordine alfabetico, `struct` nell'ordine dei campi |
| Non ASCII | `\u00e8` salvo `ensure_ascii=False` | lasciato com'è |
| `<`, `>`, `&` | lasciati | `\u003c` e simili, salvo `SetEscapeHTML(false)` |
| `1.0` | `1.0` | `1` |
| Lettura di numeri | intero o decimale | `float64` in `any`: oltre 2^53 perde cifre, usa `UseNumber` |

Se l'uscita JSON è confrontata come testo (firme, impronte, cache) queste differenze sono visibili a chi la usa. Se è letta come dati, contano solo le ultime due.

## Concorrenza

- Il GIL nascondeva corse su dizionari e contatori. In Go due goroutine sulla stessa `map` fermano il programma: `sync.Mutex`, o un solo proprietario.
- `asyncio` esegue un solo compito alla volta tra un `await` e l'altro; le goroutine no. Il codice tra due `await` che contava su questo va protetto.
- Prova con `go test -race ./...` sui test portati.
- La variabile del ciclo catturata da una funzione: prima di Go 1.22 è una sola per tutto il ciclo, come in Python; da 1.22 è una per giro. Conta la versione scritta in `go.mod`.

## Idiomi della destinazione

- Eccezione → `error` restituito, con `fmt.Errorf("...: %w", err)`. `panic` solo per errori di programmazione.
- `with` → `defer`. Attenzione: `defer` scatta a fine funzione, non a fine blocco; dentro un ciclo apri una funzione.
- Generatore → funzione con richiamo o `iter.Seq` (Go 1.23). Conserva la pigrizia se il sorgente smetteva a metà.
- Classe con un solo metodo → funzione. Ereditarietà → composizione; un'interfaccia piccola definita da chi la usa.
- `**kwargs` → `struct` di opzioni. `def f(**k)` accetta in silenzio un argomento sconosciuto, `def g(*, a=1)` dà `TypeError`; in Go un campo sconosciuto non compila. Se i nomi arrivano da fuori (JSON, configurazione), conserva ciò che faceva il sorgente.

## Strumenti

`go vet ./...` e `go test ./...`. `port-map.py` non legge Go: dà `not_run` ed elenca i file. La corrispondenza dei nomi si controlla a mano; ricorda che in Go è pubblico solo ciò che comincia con la maiuscola, quindi `get` e `Get` non sono lo stesso simbolo.
