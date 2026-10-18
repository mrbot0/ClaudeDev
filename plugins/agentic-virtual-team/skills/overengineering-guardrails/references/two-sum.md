# Caso di studio: Two-Sum

Problema: data una lista di numeri e un obiettivo, trovare due numeri della lista che sommati danno l'obiettivo.

## Versione 1: ingenua, O(N²)

Due cicli annidati: per ogni elemento si riguardano tutti i precedenti o i successivi.

- Corretta, ma ripete lavoro: il passo k+1 riscandisce i k elementi già visti, quindi il costo totale è O(N²).
- Accettabile solo con la regola 1: N piccolo e limitato.

## Versione 2: sovraingegnerizzata, O(N)

Una classe base astratta con generici, una strategia concreta, una fabbrica di ricerca definita dentro un metodo e una classe di contesto che chiama la strategia.

- Fallisce la regola 2 (astrazioni per un ciclo semplice) e la regola 4 (struttura su misura invece di una collezione standard).
- Il costo resta O(N): le astrazioni non danno nessun guadagno asintotico. Aggiungono solo indirezione e allocazioni a ogni chiamata.
- Nasconde un errore: la mappa valore → indice tiene l'ultimo indice di ogni valore, quindi i duplicati si fondono. Con la lista `[3, 3]` e obiettivo 6 restituisce nessun risultato invece di `(3, 3)`. La complessità ha reso l'errore più difficile da vedere.

## Versione 3: pragmatica, O(N)

Un solo passaggio con un insieme (`set`) di valori già visti, in una funzione. Per ogni numero si calcola il complemento (obiettivo meno numero): se è nell'insieme, si restituisce la coppia; altrimenti si aggiunge il numero all'insieme.

- Tempo O(N) in media, spazio O(N), nessuna classe in più.
- Gestisce i duplicati: con `[3, 3]` e obiettivo 6 restituisce `(3, 3)`.
- Una mappa valore → indice servirebbe solo se chi chiama volesse gli indici invece dei valori.

## Perché vince la terza

La dimostrazione per induzione, che è anche la base dei test:

- **Invariante dopo k elementi.** L'insieme contiene esattamente quei k valori e nessuna coppia tra loro dà l'obiettivo (altrimenti la funzione sarebbe già tornata).
- **Caso base.** Prima del ciclo l'insieme è vuoto, quindi l'invariante vale. Una lista vuota dà nessun risultato.
- **Passo.** Per il numero in posizione k+1, una coppia valida che finisce lì usa un complemento tra i primi k, cioè nell'insieme. Se c'è, la coppia è giusta. Se non c'è, nessuna coppia finisce in quel numero e aggiungerlo ripristina l'invariante.
- **Terminazione.** Se il ciclo finisce, l'invariante dice che nessuna coppia esiste: restituire nessun risultato è corretto.

Confronto con le regole:

| Versione | Costo | Regole | Esito |
|---|---|---|---|
| 1 | O(N²) | ammessa solo con N piccolo (regola 1) | accettabile se N è limitato |
| 2 | O(N) | viola le regole 2 e 4, errore sui duplicati | respinta |
| 3 | O(N) | rispetta tutte le regole | scelta |

I test della versione 3 seguono l'induzione: lista vuota e lista di un elemento (caso base), coppia in fondo alla lista (passo), duplicati `[3, 3]` (invariante), nessuna coppia (terminazione).

Non tutti i problemi scendono a O(N): l'ordinamento per confronti, per esempio, non può fare meglio di O(N log N). L'obiettivo è il miglior limite noto per il problema, non O(N) per forza.
