---
name: bi-reporting
description: Method of the Agentic Virtual Team BI specialist - fact and dimension model with a declared grain, versioned and repeatable transformations, one single definition per metric, dashboards that answer a question - with deterministic data tests and an exact reconciliation of model totals against the source, group by group.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# bi-reporting

## Quando usare questa skill

Quando un requisito chiede report, cruscotti o un archivio analitico con metriche condivise tra più persone. La precarica `BIReporting`. Il flusso del task è in `dev-tracking`; pipeline ripetibili e migrazioni sono in `data-engineering`; qui c'è ciò che rende giusto un numero.

Non serve per un grafico dentro un'interfaccia (`FrontendEngineer`), per un'esportazione di righe o per misurare l'uso del prodotto (`product-analytics`). Se le domande sono due e la fonte è un solo database piccolo, basta una query versionata: un modello a stella senza bisogno è over-engineering.

## 1. Dalle domande alle metriche

1. Raccogli le domande di business con chi le fa, quanto spesso e quale decisione ne dipende.
2. Ricava le metriche. Ogni metrica ha **una sola definizione**, in un file versionato (salvo altro percorso, `bi/metriche.yaml`): report e cruscotti la usano, non la riscrivono.
3. Se due reparti danno allo stesso nome due significati ("ricavi" con e senza IVA), non scegliere e non fare la media: sono due metriche con due nomi, e la scelta dei nomi è dell'utente.

```yaml
metrics:
  - name: ricavi_netti
    definition: importo delle righe pagate meno quello dei resi, senza IVA, per mese dell'ordine in ora italiana
    unit: EUR
    aggregate: sum                      # sum, count (valori presenti), count_distinct
    model: {table: fatto_vendite, column: importo}
    source: {table: ricavi_netti, column: importo}   # l'esportazione della sezione 5, non la tabella grezza
    dimensions: [mese, {model: area, source: regione}]
    tolerance: "0"                      # facoltativa, per gruppo; vale 0
```

La `definition` dice ciò che i campi non dicono: che cosa è escluso, quale data conta, quale fuso, quale cambio. È lì che due numeri "uguali" divergono.

Un rapporto (margine, tasso di conversione, media) si definisce come due metriche, numeratore e denominatore, e si divide **dopo** aver sommato.

| Sbagliato | Giusto |
|---|---|
| media dei margini percentuali dei negozi | margine totale diviso ricavi totali |
| somma dei clienti attivi dei 12 mesi | `count_distinct` sull'anno: lo stesso cliente sta in più mesi |
| somma delle giacenze di fine giorno | giacenza dell'ultimo giorno: non si somma nel tempo |

## 2. Fatti e dimensioni

- **Prima la granularità**, in una frase: "una riga per riga d'ordine". Ogni colonna del fatto deve avere senso a quel livello: la spedizione dell'ordine ripetuta su ogni riga raddoppia i costi. Granularità diverse sono fatti diversi.
- Il fatto contiene misure e chiavi; i testi stanno nelle dimensioni.
- La dimensione ha una chiave propria, più quella della fonte. Un join tra due fatti passa sempre da dimensioni comuni, mai riga con riga.
- **Mai una chiave vuota nel fatto.** Se il cliente non c'è, la riga punta a un elemento "sconosciuto" della dimensione: con un NULL il join la perde e il totale scende senza errori.
- Attributi che cambiano (l'area di un cliente): decidi con l'utente se il passato si legge con il valore di allora o con quello di oggi. Con quello di allora servono più righe per elemento, con date di validità che non si sovrappongono.
- Importi in decimali esatti o interi in centesimi, mai in virgola mobile. La valuta è una colonna; il cambio si applica una volta sola, nella trasformazione, con la data dichiarata.
- Il giorno ha un fuso: un ordine delle 23:30 UTC del 31 è del mese dopo in Italia. Il fuso del report si scrive nella definizione.

## 3. Trasformazioni

- File SQL o modelli dbt nel repository, mai query scritte nello strumento dei cruscotti: lì nessuno le rivede e nessuno le prova.
- Tre passi: copia della fonte senza modifiche, pulizia (tipi, nomi, doppioni), modello. Ogni passo si può rifare da capo con lo stesso risultato.
- I dati in ritardo: quanti giorni si ricalcolano a ogni esecuzione, scritto e motivato.
- Le righe scartate finiscono in una tabella con il motivo. Un filtro silenzioso è la causa più comune di un totale che non torna.
- Le tabelle derivate per velocità si costruiscono dal fatto, non dalla fonte: altrimenti sono una seconda definizione.

## 4. Prove sui dati

Si scrivono **prima** della trasformazione, un file per modello (`bi/prove.yaml`), e girano a ogni caricamento, prima di pubblicare.

```yaml
tables:
  fatto_vendite:
    - not_null: [mese, cliente_id, importo]
    - unique: [ordine_id, riga]                       # la granularità dichiarata
    - relationship: {columns: [cliente_id], table: dim_cliente, to: [id]}
    - accepted_values: {column: stato, values: ["pagato", "reso"]}
    - row_count: {min: 1000}
  dim_cliente:
    - unique: [id]
```

```
python "${CLAUDE_PLUGIN_ROOT}/skills/bi-reporting/scripts/data-tests.py" --root "${CLAUDE_PROJECT_DIR}" --data bi/modello.db --tests bi/prove.yaml
```

- Minimo per ogni fatto: `unique` sulla granularità, `not_null` su chiavi e misure, `relationship` verso ogni dimensione, `row_count` con un minimo credibile. Per ogni dimensione: `unique` sulla chiave.
- `unique` su una chiave con una parte vuota è un errore: un database non vede il doppione. Se la colonna è davvero facoltativa scrivi `unique: {columns: [email], allow_null: true}`.
- In `values` ogni voce sta tra virgolette: YAML legge `NO` come falso e `010` come 8.
- Una prova che fallisce si risolve nella trasformazione o nella fonte. Allargare `values` o togliere la prova per farla passare va scritto nel report con il motivo.

## 5. Riconciliazione con la fonte

Le prove dicono che le tabelle sono sane, non che il numero è giusto. Ogni metrica si confronta con la fonte, per ogni combinazione delle dimensioni.

La fonte non conosce la definizione. **Filtro, segno dei resi e periodo con il suo fuso stanno nella query che la esporta**, un file versionato per metrica, scritto partendo dalla `definition` e **non copiato dalla trasformazione**: due query uguali sbagliano allo stesso modo e i totali tornano. Per PostgreSQL, `bi/fonte/ricavi_netti.sql`:

```sql
COPY (
  SELECT to_char(creato_il AT TIME ZONE 'Europe/Rome', 'YYYY-MM') AS mese, regione,
         CASE stato WHEN 'reso' THEN -importo ELSE importo END AS importo
  FROM righe_ordine WHERE stato IN ('pagato', 'reso')
) TO STDOUT WITH (FORMAT csv, HEADER, FORCE_QUOTE *)
\g fonte/ricavi_netti.csv
```

`psql -X -f bi/fonte/ricavi_netti.sql` crea `fonte/ricavi_netti.csv`, una riga per riga d'ordine. Qui `creato_il` è un `timestamptz`: su un `timestamp` senza fuso la stessa espressione sposta l'ora al contrario. Il segno e il filtro si chiedono a chi risponde della fonte: un gestionale scrive i resi in negativo, un altro in positivo. Poi:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/bi-reporting/scripts/totals-reconcile.py" --root "${CLAUDE_PROJECT_DIR}" --model bi/modello.db --source fonte --metrics bi/metriche.yaml --source-null ''
```

- La fonte è il sistema che fa fede (gestionale, fatturazione), non la copia da cui è nato il modello: quella prova solo l'ultimo passo.
- `--metrics` riceve **tutti** i file che definiscono metriche, anche quelli di altri cruscotti: solo così si vedono due definizioni diverse.
- Un totale generale uguale non basta: un'area assegnata male sposta un importo e il totale resta uguale. Metti sempre almeno il periodo e la dimensione più usata nei report.
- La tolleranza vale 0. Si alza solo per un arrotondamento che sai spiegare (un centesimo per gruppo dopo un cambio), scritto in `definition`. Mai per far tornare i conti. Se ogni gruppo è entro la tolleranza ma il totale generale no, lo script conta gli scarti in più e in meno: molto sbilanciati sono un errore, alla pari un avviso da spiegare. Anche l'arrotondamento per eccesso a metà, il più comune, pende da una parte: tieni i decimali nel modello e arrotonda dopo la somma.
- Il modello e la fonte vanno letti nello stesso momento, o fino alla stessa data: altrimenti la differenza sono gli ordini di oggi.

Quando non torna, guarda le righe dei due gruppi:

| Il modello ha | Causa probabile |
|---|---|
| di più, con più righe | un join che moltiplica: dimensione con chiave ripetuta, o due fatti uniti riga con riga |
| di più, con le stesse righe | conversione applicata due volte, resi con il segno sbagliato |
| di meno, con meno righe | join che perde le righe senza riferimento, filtro, dati in ritardo |
| di meno in un gruppo e di più in un altro | fuso della data, attributo di oggi al posto di quello di allora |
| gruppi che mancano da una parte e dall'altra | dimensioni scritte in modo diverso: maiuscole, spazi, `2026-01` e `2026-01-01` |

## 6. Esportare in CSV

I due script leggono un file SQLite o una cartella con un `<tabella>.csv` per tabella: UTF-8, separatore virgola, intestazione. Non si collegano ai database: esporti tu, da un ambiente di prova o da una copia in sola lettura.

- Numeri con il punto e **senza separatore delle migliaia**.
- Se il file ha la virgola decimale dichiara `--source-decimal ,` (o `--model-decimal ,`). Senza, `1.234` e `1,5` non si interpretano e l'esito è `not_run`.
- Se i NULL sono scritti con una parola dichiarala **tra virgolette**: `--null '\N'` per `data-tests.py`, `--source-null` e `--model-null` per `totals-reconcile.py`. Senza virgolette la shell passa `\N` come `N`. R e pandas scrivono spesso `NA`, Excel `#N/A` o `#N/D`.
- `NA` è anche Napoli. Se quelle parole sono testi veri, esporta tutto tra virgolette tranne i NULL e dichiara il marcatore vuoto, come nella sezione 5: `FORCE_QUOTE *` e `--source-null ''`.
- Viste, tabelle virtuali e colonne SQLite calcolate a ogni lettura non si leggono: esporta quelle tabelle in CSV.
- Le esportazioni con dati reali non si versionano e si cancellano a fine lavoro.

## 7. Report e cruscotti

- Un cruscotto risponde a poche domande della stessa persona. Ogni numero ha accanto periodo, unità, data dell'ultimo caricamento e un confronto (mese prima, obiettivo): da solo non dice se è buono.
- La scelta dei grafici si concorda con `DataVisualization`, "tramite il manager". Se non è disponibile dillo nel report e tieni il minimo: linee per il tempo, barre che partono da zero per i confronti, una tabella per i valori esatti, mai due scale sullo stesso asse.
- Un caricamento fallito si vede: il cruscotto mostra la data dei dati, non un numero vecchio come se fosse nuovo.
- Chi vede che cosa è un requisito. I permessi stanno nei dati, non nel filtro della pagina. Un gruppo di poche persone rende riconoscibile una persona: soglia minima e regole si chiedono a `ComplianceRegulatory`.

## Script

| Comando | Cosa fa | Codici |
|---|---|---|
| `data-tests.py --data D --tests T [--null X]` | esegue le prove su ogni tabella, in una lettura | `NULLS_FOUND`, `DUPLICATE_KEYS`, `RELATIONSHIP_BROKEN`, `VALUE_NOT_ACCEPTED`, `ROW_COUNT_MISMATCH`, `COLUMN_MISSING`, `INPUT_INVALID`, `INPUT_NOT_FOUND`, `INPUT_OUTSIDE_ROOT`, `INPUT_UNREADABLE`, `INPUT_TOO_LARGE` (`fail`); `NULL_AMBIGUOUS`, `TABLE_EMPTY`, `COLUMN_NOT_COMPARED`, `SAMPLE_INCOMPLETE` (avvisi, `not_run`); `NULL_AS_TEXT`, `NULLS_FOUND` nelle colonne facoltative, `TABLE_EMPTY` se la tabella ha solo `row_count` (avvisi) |
| `totals-reconcile.py --model M --source S --metrics F...` | confronta ogni metrica con la fonte, gruppo per gruppo | `TOTALS_MISMATCH`, `METRIC_AMBIGUOUS`, `NUMBER_INVALID`, `COLUMN_MISSING` e gli stessi `INPUT_*` (`fail`); `NUMBER_AMBIGUOUS`, `NULL_AMBIGUOUS`, `TABLE_EMPTY`, `NOT_ENOUGH_DATA`, `COLUMN_NOT_COMPARED` (avvisi, `not_run`); `NOT_COMPARED`, `NULLS_FOUND`, `METRIC_AMBIGUOUS` per una definizione ripetuta uguale, `TOTALS_MISMATCH` per piccoli scarti che insieme superano la tolleranza (avvisi) |

- Vuoto vuol dire NULL, testo vuoto o solo spazi. In una somma non conta, come in SQL, ma si dichiara quante celle sono.
- Nessun valore letto nel modello o nella fonte (`NOT_ENOUGH_DATA`): 0 uguale a 0 non è un confronto. Di solito è la colonna sbagliata.
- Il marcatore dichiarato non compare mai e ci sono parole come `NULL`, o c'è ancora un `\N`: `NULL_AMBIGUOUS`, non `pass`.
- Un importo con `NaN`, valuta, esponente o separatore delle migliaia ferma la metrica (`NUMBER_INVALID`): un totale calcolato saltando celle non è un totale.
- Le somme sono decimali esatte. Una colonna in virgola mobile dà differenze di miliardesimi: il rilievo lo dice, si corregge la colonna.
- I valori, i totali e i nomi dei gruppi non compaiono mai: ci sono la tabella, la colonna, il numero di riga e i conteggi. In un CSV la riga è quella del file, in SQLite la posizione nella lettura.
- `untested` elenca le tabelle senza prove: spiega nel report perché ne sono senza.
- Limiti: 2 GiB per file, 200.000 gruppi per metrica, 3 milioni di chiavi per tabella. Oltre, l'esito lo dice.

Se uno script manca o dà `not_run`, dichiaralo nel report: il controllo non è eseguito e non è un successo.
