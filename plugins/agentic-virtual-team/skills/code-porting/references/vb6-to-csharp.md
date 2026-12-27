# Da VB6 a C#

I casi di prova di C# sono stati eseguiti con .NET Framework (compilatore di Windows PowerShell 5.1). Per VB6 sono stati eseguiti con VBScript, che ha le stesse regole su arrotondamenti, `\`, `Mod`, date e concatenazione; ciò che VBScript non ha (tipi dichiarati, moduli, form, `Option Compare`) è scritto dalla documentazione e **non è stato eseguito**.

## Differenze che cambiano il comportamento

| Differenza | VB6 | C# | Caso di prova |
|---|---|---|---|
| Conversione a intero | `CInt(2.5)` = 2, `CInt(3.5)` = 4: arrotonda al pari | `(int)2.9` = 2 tronca; usa `Convert.ToInt32` | 2.5, 3.5, -2.5, 2.9 |
| Divisione intera | `\` arrotonda prima gli operandi: `7.5 \ 2` = 4 | `/` tra interi tronca | operandi con la virgola |
| `Mod` | arrotonda prima: `7.5 Mod 2` = 0 | `7.5 % 2` = 1.5 | operandi con la virgola |
| `/` | sempre con la virgola | tra due `int` tronca | 7 / 2 |
| `Integer` | 16 bit; oltre 32767 errore 6 | `int` a 32 bit, va a capo in silenzio | 40000; valore massimo più 1 |
| `Int` e `Fix` | `Int(-3.7)` = -4, `Fix(-3.7)` = -3 | `Math.Floor`, `Math.Truncate` | negativi |
| `Currency` | 4 decimali: 1.23456 → 1.2346 | `decimal` ne tiene 28 | importo con 5 decimali |
| `True` | -1 | `Convert.ToInt32(true)` = 1 | booleano salvato o sommato |
| `And`, `Or` | valutano sempre i due lati; sui numeri sono operazioni sui bit: `5 And 2` = 0 | `&&` si ferma al primo | secondo lato che ha effetti o dà errore |
| `Not 1` | -2, cioè vero | `!` solo su `bool` | `If Not InStr(...)` |
| Argomenti | `ByRef` se non è scritto altro | per valore | funzione che modifica un parametro |
| Vettori | `Dim a(3)` ha 4 elementi; la base può essere 1 | `new int[3]` ne ha 3 | primo e ultimo elemento |
| `Dim a, b As Integer` | `a` è `Variant` | tipi separati | valore non intero in `a` |
| Testo | `InStr` e `Mid` partono da 1; `InStr` dà 0 se non trova | da 0; `IndexOf` dà -1 | testo assente, primo carattere |
| `Mid` oltre la fine | `Mid("abc", 2, 9)` = `bc` | `Substring` dà un'eccezione | lunghezza eccessiva |
| `+` tra testo e numero | `"5" + 3` = 8, `"5" & 3` = 53 | `"5" + 3` = `53` | numero letto da una casella |
| `Null` | `Null + 1` = `Null`, `Null & "x"` = `x` | nessun equivalente: `DBNull` non si propaga | colonna nulla in un calcolo |
| `Empty` | uguale a 0 **e** a `""` | non esiste | variabile mai assegnata |
| Data zero | 30/12/1899 | 1/1/0001; usa `DateTime.FromOADate` | data vuota, date salvate come numero |
| `Val` | `Val("12px")` = 12, sempre con il punto | `int.Parse` dà un'eccezione | testo con unità, virgola italiana |
| `Str(5)` | `" 5"`, con uno spazio davanti | `"5"` | numero in un file a larghezza fissa |
| Limite del `For` | calcolato una volta | la condizione si rivaluta a ogni giro | elenco modificato nel ciclo |
| `Option Compare Text` | confronti senza maiuscole in tutto il modulo | `==` le distingue | codici scritti in modi diversi |

## `On Error Resume Next`

Non è un `try` vuoto attorno al blocco: ogni istruzione prosegue da sola. Dopo un errore la variabile **conserva il valore di prima** (`i = 7`, poi `i = 1 / 0`: `i` resta 7), e `Err` resta acceso finché non lo si azzera.

1. Elenca le istruzioni del blocco che possono fallire davvero.
2. Per ognuna scrivi un test con l'errore: valore finale e istruzioni seguenti eseguite.
3. Traduci ognuna con il suo controllo (`TryParse`, `File.Exists`) o un `try` stretto, che lascia la variabile com'era.
4. Un `If Err.Number <> 0` più sotto può riferirsi a un errore di molte righe prima.

`On Error GoTo etichetta` con `Resume` ritenta l'istruzione: è un ciclo con un limite, che il sorgente forse non aveva. Segnalalo.

## Oggetti e risorse

- `Class_Terminate` scatta appena sparisce l'ultimo riferimento; il finalizzatore di C# quando capita. File, transazioni e cursori → `IDisposable` e `using`.
- Le proprietà predefinite spariscono: `txtNome = "x"` era `txtNome.Text = "x"`; `rs("nome")` era `rs.Fields("nome").Value`.
- Il nome di un form usato come variabile crea un'istanza sola condivisa: chi la riapre ritrova i valori vecchi.
- `DoEvents` permette di rientrare nello stesso gestore. Con `async` il problema resta: disattiva il comando mentre lavora, se il sorgente lo faceva.
- Le variabili dei moduli `.bas` sono globali. Elenca chi le scrive prima di farne campi.

## Idiomi della destinazione

- `Variant` → il tipo vero, dopo aver letto tutti i valori che riceve. `object` e `dynamic` solo ai confini COM.
- Importi in `decimal`, con l'arrotondamento a 4 cifre dove il sorgente usava `Currency`.
- SQL composto con `&` → parametri. L'esito deve restare lo stesso, apostrofi compresi: segnala il cambio.

## Strumenti

`module-order.py` e `port-map.py` non leggono VB6: elencano `.bas`, `.cls` e `.frm` e danno `not_run`. L'ordine si ricava dai riferimenti nel `.vbp`. Per i calcoli puoi provare una funzione isolata con `cscript //nologo prova.vbs`.
