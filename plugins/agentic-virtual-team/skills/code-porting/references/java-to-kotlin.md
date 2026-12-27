# Da Java a Kotlin

Il lato Java dei casi di prova è stato eseguito con Java 15. Il lato Kotlin è scritto dalla documentazione e **non è stato eseguito**. Il convertitore dell'IDE aiuta con la sintassi: non decide i nulli e non trova le differenze qui sotto.

## Differenze che cambiano il comportamento

| Differenza | Java | Kotlin | Caso di prova |
|---|---|---|---|
| `==` tra oggetti | identità: `Integer` 127 è uguale, 128 no | `equals`; l'identità è `===` | due `Integer` a 128, due stringhe costruite |
| `equals` tra tipi diversi | `Integer.valueOf(1).equals(1L)` = `false` | `1 == 1L` non compila; `1.equals(1L)` = `false` | chiave `Int` cercata in una mappa di `Long` |
| `split` | espressione regolare; toglie i vuoti in coda: `"a,,b,,"` → `[a, , b]` | testo, e tiene i vuoti in coda | `"a,,b,,"`, `"a.b"` diviso per `.`, `""` |
| Carattere più numero | `'a' + 1` = 98 | `'a' + 1` = `'b'` | calcolo di codici o cifre |
| `switch` | prosegue nel caso dopo se manca `break` | `when` non prosegue | valore di un caso senza `break` |
| `switch` senza caso | non fa nulla | `when` usato come espressione deve essere completo; come istruzione solo su `enum`, `sealed` e `Boolean` (errore da Kotlin 1.7). Il ramo che manca è `else -> {}`, non un errore nuovo | valore non previsto |
| Valore nullo da Java | libero | tipo di piattaforma `T!`: l'errore arriva dove si usa, o al parametro non nullo | `null` da ogni chiamata a codice Java |
| Eccezioni controllate | il compilatore obbliga | nessun obbligo: i `catch` spariscono senza avviso | errore di lettura o di rete |
| `list.remove(1)` su `List<Integer>` | toglie l'indice 1 | `remove(1)` toglie il valore; l'indice è `removeAt(1)` | `[5, 6, 7]` |
| Liste di sola lettura | `List.of` non si modifica | `List` è solo una vista: chi ha la lista mutabile la cambia | modifica dopo la restituzione |
| `data class` | `equals` scritto a mano | usa **tutti** i campi del costruttore, e gli array per identità | due oggetti che differiscono in un campo ignorato |
| `String.format` | lingua predefinita: `1,50` in italiano | `"%.2f".format(x)` fa lo stesso | esegui con la lingua `it-IT` |
| Ordine di inizializzazione | un metodo ridefinito chiamato dal costruttore vede i campi non ancora assegnati | uguale, e un `val` non nullo può risultare `null` | classe base che chiama un metodo aperto |

Restano uguali, e vanno conservati: interi che vanno a capo, divisione e resto verso zero, `Math.round(-2.5)` = -2 (`kotlin.math.round` invece arrotonda al pari: `round(2.5)` = 2.0), `HashMap` senza ordine. Attenzione al contrario: `mutableMapOf` e `toMap` in Kotlin conservano l'ordine di inserimento, quindi un'uscita prima casuale diventa stabile. Non è un problema, ma non scrivere test che lo pretendano se la mappa torna a Java.

## Nulli

1. Prima leggi le annotazioni `@Nullable` e `@NonNull`; poi guarda chi chiama. Senza prova il tipo è `T?`.
2. `!!` non è una traduzione: è un errore spostato. Ammesso solo dove Java dava già `NullPointerException` in quel punto.
3. `"x" + null` in Java è `"xnull"`, e in Kotlin pure: se finiva in un'uscita, si conserva.
4. `Optional` nelle interfacce pubbliche resta `Optional` finché ci sono chiamanti Java.

## Chi chiama ancora da Java

Durante il porting i due linguaggi convivono: l'interfaccia vista da Java non deve cambiare.

| In Java | In Kotlin |
|---|---|
| metodo statico | `companion object` con `@JvmStatic`, o funzione di file con `@file:JvmName` |
| campo pubblico | `@JvmField` |
| più versioni dello stesso metodo | valori predefiniti con `@JvmOverloads` |
| `throws IOException` | `@Throws(IOException::class)` |
| classe estendibile | `open`: in Kotlin le classi e i metodi sono chiusi. Anche Spring e Mockito ne hanno bisogno, o il relativo plugin del compilatore |

## Idiomi della destinazione

- Classe di soli dati → `data class`, dopo aver confrontato `equals`, `hashCode` e `toString` con gli originali.
- Catena di `if (x != null)` → `?.` e `?:`. Non annidare `let`.
- `stream()` → operazioni sulle collezioni; sono immediate, gli stream erano pigri. Con effetti collaterali o elenchi enormi usa `asSequence()`.
- Classe di funzioni statiche → funzioni di file.
- Thread ed `ExecutorService` restano tali. Le coroutine sono un altro progetto.

## Strumenti

Compilatore e test del progetto (`./gradlew test`). `port-map.py` non legge Java e Kotlin: dà `not_run`. Per una libreria con chiamanti esterni confronta le firme con lo strumento del progetto, se ce n'è uno (`japicmp`, `apiCheck`).
