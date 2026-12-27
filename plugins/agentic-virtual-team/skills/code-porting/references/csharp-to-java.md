# Da C# a Java

Casi di prova eseguiti: C# con .NET Framework (compilatore di Windows PowerShell 5.1), Java 15. .NET moderno **non è stato eseguito**: dove cambia rispetto al Framework è scritto.

## Differenze che cambiano il comportamento

| Differenza | C# | Java | Caso di prova |
|---|---|---|---|
| `==` tra stringhe | contenuto | identità: usa `equals` | due stringhe costruite a parte |
| `==` tra `decimal` | `1.0m == 1.00m` è vero | `BigDecimal.equals` tiene conto della scala: `false`; usa `compareTo` | 1.0 e 1.00, anche come chiavi di mappa |
| `Math.Round(2.5)` | al pari: 2 | `Math.round(2.5)` = 3; il pari è `Math.rint` | 2.5, 3.5, -2.5 |
| `Convert.ToInt32(2.5)` | arrotonda al pari: 2 | `(int) 2.5` tronca | 2.5, 3.5, 2.9 |
| `Substring` | `(inizio, lunghezza)`: `"abcdef".Substring(1, 3)` = `bcd` | `(inizio, fine)`: `substring(1, 3)` = `bc` | inizio diverso da zero |
| `Split(',')` | tiene i vuoti: `a,,b,` → 4 parti | toglie quelli in coda: 3 parti; `split(",", -1)` li tiene | testo che finisce col separatore |
| Chiave assente | `KeyNotFoundException` | `get` dà `null` | chiave che non c'è |
| `struct` | copia a ogni assegnazione | oggetto condiviso | modifica la copia, rileggi l'originale |
| `byte` | da 0 a 255 | da -128 a 127: `(byte) 200` = -56; usa `& 0xFF` | byte 200 |
| `uint`, `ulong` | esistono | mancano: `long`, o `Integer.compareUnsigned` | valore oltre 2^31 |
| `checked` | dà `OverflowException` | gli operatori vanno a capo: `Math.addExact` | valore massimo più 1 |
| `"a" + null` | `a` | `anull` | campo nullo in un messaggio o in una chiave |
| LINQ pigro | la condizione si valuta quando si legge | lo `Stream` anche, ma si legge **una volta sola** | cambia la soglia dopo la query; leggi due volte |
| Conversione con la lingua | `(1.5).ToString()` in italiano è `1,5`; `double.Parse("1.5")` dà 15 | `Double.parseDouble` vuole sempre il punto; `String.format` usa la lingua | esegui con la lingua `it-IT` |
| Confronto di testo | `string.Compare("a", "B")` segue la lingua: negativo | `"a".compareTo("B")` segue i codici: positivo; usa `Collator` | elenco con maiuscole e accenti |
| `DateTime` | `Kind` può non essere specificato | tipi separati: `LocalDateTime`, `Instant`, `ZonedDateTime` | valore letto dal database senza fuso |
| Precisione del tempo | 100 ns (`Ticks`) | nanosecondi | orario salvato e riletto |

`double.ToString()`: il Framework scrive 15 cifre (`0.1 + 0.2` = `0.3`), .NET Core 3.0 e successivi e Java la forma completa (`0.30000000000000004`). Se il sorgente è sul Framework e il numero finisce in un file, la differenza si vede. Anche `100.0`: `100` in C#, `100.0` in Java.

## Costrutti senza un gemello

| C# | Java |
|---|---|
| `decimal` (28-29 cifre, scala conservata) | `BigDecimal` da **testo**, mai da `double`; la divisione vuole scala e arrotondamento, o dà `ArithmeticException` con 1/3 |
| proprietà | metodi `get` e `set`; `record` se immutabile |
| `using` | `try` con risorse e `AutoCloseable` |
| `async`/`await` | `CompletableFuture`, o thread virtuali da Java 21. Conserva l'ordine degli effetti e la cancellazione |
| `event`, delegati multipli | elenco di ascoltatori: i delegati si chiamano in ordine e l'eccezione del primo ferma gli altri |
| `out`, `ref` | risultato composto (`record`) |
| metodi di estensione | metodi statici |
| `yield return` | `Iterator` o `Stream`; il codice non parte finché nessuno legge |
| tipi generici a esecuzione (`typeof(T)`) | cancellati: passa `Class<T>` |
| eccezioni | Java ha quelle controllate: scegli per livello, non aggiungere `catch` vuoti |
| `int?` | `Integer`: con un valore assente `<` e `>` in C# danno `false`, in Java `NullPointerException`. `==` tra due assenti è vero in entrambi, ma tra due `Integer` confronta l'identità: usa `Objects.equals` |

## Idiomi della destinazione

- Nomi: `CaricaOrdine` diventa `caricaOrdine`; `port-map.py` non legge questi linguaggi, tieni l'elenco a mano.
- `IEnumerable<T>` nei parametri → `Collection<T>` o `Iterable<T>`, non `Stream<T>`.
- `Dictionary` → `HashMap`; se il sorgente contava sull'ordine di inserimento, che C# non promette ma di solito dà, usa `LinkedHashMap`.
- Un `namespace` → un pacchetto; `internal` → visibilità di pacchetto, che è più stretta.

## Strumenti

Compilatore e test del progetto (`mvn test`, `gradle test`). Per un servizio HTTP confronta i due contratti con `api-surface-diff.py --old <vecchio> --new <nuovo>`.
