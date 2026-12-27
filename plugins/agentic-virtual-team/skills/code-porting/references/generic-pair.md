# Coppia non prevista

Modello per una coppia di linguaggi senza un riferimento suo. Riempilo **prima** di tradurre, per i soli costrutti che il modulo usa, e allega la tabella al report. Un dubbio si risolve eseguendo le due versioni, non a memoria.

## 1. Domande sulle semantiche

| Tema | Domanda | Caso di prova |
|---|---|---|
| Divisione intera e resto | con i negativi tronca o arrotonda in giù? | -7 e 2, -7 e 3, divisore zero |
| Interi | quanti bit? va a capo, dà errore o cresce? | massimo più 1, minimo negato |
| Arrotondamento | la metà va al pari o lontano da zero? | 2.5, 3.5, -2.5, 2.675 a due cifre |
| Virgola mobile | singola o doppia precisione? quante cifre scrive? | 0.1 + 0.2, 100.0, 1e16, `NaN`, -0.0 |
| Decimali esatti | tipo, scala, arrotondamento della divisione | 1 / 3, 1.0 e 1.00 |
| Testo | `length` conta byte, unità o caratteri? | `è`, un'emoji, testo vuoto |
| Codifica | qual è quella predefinita in lettura e scrittura? | file con accenti, con e senza BOM |
| Ordine del testo | per codice o per lingua? | `a`, `B`, `à`, `1` |
| Valore assente | nullo, vuoto e zero sono distinti? | i tre casi su ogni campo facoltativo |
| Uguaglianza | contenuto o identità? | due oggetti uguali costruiti a parte |
| Vero e falso | quali valori valgono falso? | 0, `""`, elenco vuoto, `"0"` |
| Collezioni | l'ordine è garantito? l'ordinamento è stabile? | 3 chiavi, due voci con la stessa chiave |
| Copia | l'assegnazione copia o condivide? | modifica la copia, rileggi l'originale |
| Fuori misura | errore, valore vuoto o memoria sporca? | indice pari alla lunghezza, indice negativo |
| Errori | eccezione, valore, o nulla? | errore a metà di un ciclo: che cosa resta fatto? |
| Date | fuso implicito? precisione? | notte del cambio d'ora, 29 febbraio |
| Numeri e lingua | la conversione segue la lingua del sistema? | esegui con `it-IT` e con `en-US` |
| Valutazione | `and` e `or` si fermano? gli argomenti in che ordine? | secondo lato con un effetto |
| Pigrizia | la sequenza si calcola subito? si può rileggere? | cambia la fonte dopo averla definita |
| Concorrenza | che cosa era protetto senza dirlo? | due richieste insieme sullo stesso dato |
| Risorse | quando si chiude un file o una connessione? | errore prima della chiusura |
| Vita dello stato | che cosa sopravvive tra due chiamate? | due chiamate di fila |

## 2. Forma della riga

Per ogni risposta che differisce:

| Differenza | Sorgente | Destinazione | Caso di prova | Eseguito su |
|---|---|---|---|---|
| resto dei negativi | `-7 % 3` = 2 | `-7 % 3` = -1 | `quota(-7, 3)` | sorgente e destinazione |

"Eseguito su" ha tre valori: `sorgente e destinazione`, `solo sorgente`, `nessuno`. Le righe `nessuno` sono dubbi: vanno nella sezione `Dubbi` del report.

## 3. Librerie

Per ogni libreria del sorgente scegli, in quest'ordine:

1. la libreria standard della destinazione;
2. una libreria già nel progetto di destinazione;
3. una dipendenza nuova: la chiedi "tramite il manager", la aggiunge `DependencyManager`;
4. il codice portato a mano, solo se piccolo e provato.

Due librerie con lo stesso nome in due linguaggi non sono la stessa. Controlla valori predefiniti, tempi massimi, tentativi, codifica ed espressioni regolari: gruppi con nome, `\d` su cifre non latine, `$` e a capo finale.

## 4. Idiomi

Elenca al massimo dieci costrutti del modulo con la forma scelta nella destinazione. Una riga ciascuno: costrutto, forma idiomatica, che cosa va conservato. Esempio: "generatore → flusso; conserva che si ferma al primo errore".

## 5. Che cosa resta a mano

- Se uno dei due linguaggi non è Python, JavaScript o TypeScript, `module-order.py` e `port-map.py` danno `not_run`. Scrivi la tabella dei nomi `vecchio | nuovo | file` e contala contro il sorgente.
- Senza un compilatore o un ambiente del sorgente non puoi provare i test di caratterizzazione: `NEEDS_CONTEXT`. I risultati attesi non si inventano.
- Una coppia usata per più di un modulo merita il suo riferimento: proponilo "tramite il manager" con la tabella già provata.
