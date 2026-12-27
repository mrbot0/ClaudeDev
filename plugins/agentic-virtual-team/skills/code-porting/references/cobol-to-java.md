# Da COBOL a Java

Il lato Java dei casi di prova è stato eseguito con Java 15. Il lato COBOL è scritto dalla documentazione e **non è stato eseguito**: i risultati dipendono dal compilatore e dalle sue opzioni (`TRUNC`, `ARITH`, `NUMPROC`). Scrivi nel report quali usa il sistema sorgente prima di tradurre un calcolo.

## Differenze che cambiano il comportamento

| Differenza | COBOL | Java | Caso di prova |
|---|---|---|---|
| Decimali | `PIC S9(5)V99`: base dieci, scala fissa | mai `double`; `BigDecimal` con scala fissa, o `long` in centesimi | 0.10 sommato dieci volte |
| Assegnazione | tronca le cifre decimali in più | `setScale(2, RoundingMode.DOWN)` | 12.349 → 12.34 |
| `ROUNDED` | la metà si allontana da zero | `RoundingMode.HALF_UP` | 2.345 → 2.35, -2.345 → -2.35 |
| Cifre intere in più | perse in silenzio, di norma: 123456 in `PIC 9(4)` → 3456 | restano: `remainder(10^n)` | valore più grande del campo |
| `ON SIZE ERROR` | il campo resta com'era e si esegue il ramo | controlla la misura **prima** di assegnare | totale che supera il campo |
| Campo senza segno | -5 in `PIC 9(3)` → 5 | il segno resta | importo negativo in un campo senza `S` |
| Risultati intermedi | precisione decisa dal compilatore | `BigDecimal` li tiene tutti; la divisione vuole una scala | `a / b * c` contro `a * c / b` |
| Confronto di testo | il più corto si riempie di spazi: `"AB  "` = `"AB"` | `equals` dà `false` | codici con spazi in coda |
| `MOVE` di testo | taglia a destra o riempie di spazi | nessuno dei due | testo più lungo e più corto del campo |
| Ordine dei caratteri | EBCDIC: minuscole, maiuscole, cifre | cifre, maiuscole, minuscole | ordinamento di `A1`, `a1`, `11` |
| `WORKING-STORAGE` | conserva i valori tra una `CALL` e l'altra | una variabile locale riparte da capo | due chiamate di fila nello stesso processo |
| Valori iniziali | senza `VALUE` non sono definiti | zero o `null` | primo record elaborato |
| `REDEFINES` | la stessa memoria letta con due forme | nessun equivalente | un record per ogni forma |
| `IF campo NUMERIC` | falso per spazi e cifre sporche | `parse` dà un'eccezione | campo numerico pieno di spazi |
| Data a due cifre | finestra scelta dal programma | `yy` ha una finestra sua | anni 49, 50, 99, 00 |

## Struttura

- **Paragrafi e `PERFORM A THRU B`**: esegue tutti i paragrafi in mezzo, e un paragrafo prosegue in quello dopo se nessuno lo ferma. Disegna il flusso prima di fare i metodi. Un `GO TO` verso l'uscita è un `return`.
- **`PERFORM VARYING ... UNTIL`**: il controllo viene prima, salvo `WITH TEST AFTER`. A fine ciclo l'indice ha il primo valore che ha fermato il ciclo, e spesso è usato dopo.
- **`EVALUATE`** non prosegue nel caso seguente, come `switch` con le frecce.
- **Livelli 88** → costanti di una `enum` o metodi `isAnnullato()`. Più livelli 88 possono valere insieme: allora non è una `enum`.
- **`COPY`** → una classe sola per tracciato, usata da tutti i programmi. `COPY ... REPLACING` genera varianti: elencale.
- **`OCCURS`** parte da 1. **`OCCURS DEPENDING ON`** cambia la lunghezza del record.

## File e dati

1. Il tracciato è il contratto: posizione, lunghezza e forma di ogni campo. Scrivi la tabella dal `COPY` e un test che legge un record vero **anonimizzato** e lo riscrive uguale byte per byte.
2. `COMP-3` è decimale impaccato, con il segno nell'ultimo mezzo byte. `DISPLAY` con segno ha il segno sull'ultima cifra. Leggi i byte: una conversione di testo da EBCDIC li rovina.
3. La pagina codici va chiesta (`IBM280` per l'italiano, `IBM1144` se c'è l'euro, `IBM037` per gli Stati Uniti). Provala con lettere accentate e con il simbolo dell'euro.
4. `FILE STATUS`: ogni codice controllato dal programma ha un ramo in Java. `10` è la fine del file, non un errore.
5. Il punto di ripresa di un'elaborazione a lotti (checkpoint, `COMMIT` ogni n record) fa parte del comportamento.

## Idiomi della destinazione

- Un tipo per gli importi, con scala, arrotondamento e misura massima in un punto solo. Mai `setScale` sparsi nel codice.
- Un programma → una classe con ingresso e uscita espliciti. Lo stato di `WORKING-STORAGE` che serve tra una chiamata e l'altra diventa un campo, con un test che lo dimostra.
- Nomi dal glossario del dominio: `WS-TOT-IMP-LRD` diventa `totaleLordo`. Tieni la tabella dei nomi nel report.

## Strumenti

COBOL non è letto da `module-order.py` né da `port-map.py`: entrambi elencano i file e danno `not_run`. L'ordine si ricava a mano da `CALL`, `COPY` e JCL; una `CALL` con il nome in una variabile si risolve solo leggendo i valori che può avere. L'equivalenza si prova sui file prodotti.
