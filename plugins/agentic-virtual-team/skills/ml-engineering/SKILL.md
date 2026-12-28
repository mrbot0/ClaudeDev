---
name: ml-engineering
description: Method for Agentic Virtual Team specialists who train models on the project's own data - data contract, simple baseline, splits without leakage, reproducible training, metrics fixed in git before training, serving and drift monitoring - with scripts that check a CSV against its contract, look for leakage between splits and compute the metrics from the predictions.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# ml-engineering

## Quando usare questa skill

Quando progetti o scrivi un modello addestrato sui dati del progetto: previsione, classificazione, raccomandazione. La precarica `MLEngineer`. Il flusso del task è in `dev-tracking`. Un componente che chiama un modello linguistico già pronto segue `ai-integration`.

## Ordine del lavoro

1. **La decisione, non il modello.** Quale azione cambia con la previsione, quando serve la previsione, quanto costa un falso allarme e quanto un caso perso. Da qui vengono la metrica principale e la soglia.
2. **Contratto dei dati** e controllo dei file.
3. **Divisione**, prima di guardare i dati e di calcolare qualsiasi trasformazione.
4. **Baseline**: la regola in uso oggi, l'ultimo valore, una regola semplice su una colonna, una regressione con tre colonne. Si valuta sugli stessi esempi del modello. "Sempre la classe più frequente" non trova nessun positivo: con `f1`, `precision` o `recall` vale 0 e la batte anche chi tira a caso, quindi non dimostra nulla (`BASELINE_NOT_DISTINGUISHED`). Usa "sempre positivo" (non con `recall`, dove vale già 1) o una regola che trova una parte vera dei positivi: con uno o due indovinati la batte ancora il caso, e lo script non lo vede.
5. **Metriche in un commit**, poi addestramento.
6. Valutazione una volta sola sulla parte di prova. Le scelte (colonne, parametri, soglia di decisione) si fanno sulla validazione: ogni sguardo alla prova la consuma.

Se il modello non batte la baseline, l'esito è "non serve un modello": si riporta così, non si cerca una metrica in cui vince.

## Dati

- Ogni colonna ha tipo, limiti, valori ammessi e quota massima di vuoti. Il contratto si controlla a ogni consegna dei dati, anche in produzione prima di prevedere.
- Un vuoto ha un significato: non rilevato, non applicabile, zero. Decidilo prima di riempirlo; se conta, aggiungi una colonna che dice che mancava.
- pandas trasforma in decimale una colonna intera con vuoti (`7` diventa `7.0`): usa `Int64` (documentazione di pandas, letta il 2026-12-27). E legge `NA` come vuoto: nei codici dei paesi è la Namibia.
- Codici con zeri iniziali (CAP, filiali) sono testo.
- La colonna del risultato ha una sua qualità: chi l'ha scritta, quando, con quale regola. Un risultato che matura in 90 giorni non esiste per gli ultimi 90 giorni.

## Divisione senza fughe

Una fuga è un'informazione che in produzione, nel momento della previsione, non ci sarà. Dà numeri ottimi e un modello inutile.

| In produzione | Divisione | Opzioni di `leakage-check.py` |
|---|---|---|
| si prevede il futuro di oggetti già noti (le vendite degli stessi negozi) | per data: addestramento prima, prova dopo, con un intervallo pari al tempo in cui il risultato matura | `--key --time`; `--key` è una colonna diversa per ogni riga, **non** il negozio |
| arrivano persone, macchine o pazienti nuovi, con più righe ciascuno | per gruppo: tutte le righe da una parte sola | `--key --group` |
| tutte e due | per data, poi via dalla prova i gruppi già visti | `--key --time --group` |
| righe indipendenti, nessuna data | a caso, per proporzione di classe | `--key` |

- Medie, codifiche, riempimento dei vuoti, scelta delle colonne e ricampionamento si calcolano **solo sull'addestramento**, dentro la stessa pipeline del modello. Scegliere le colonne su tutti i dati fa sembrare predittivo il rumore: nell'esempio di scikit-learn 0,76 di accuratezza dove il vero è 0,5 (pagina "Common pitfalls", letta il 2026-12-27). Nessuno script lo vede dai file.
- Le finestre (media degli ultimi 30 giorni) finiscono prima del momento della previsione, non nel giorno stesso.
- Un risultato troppo bello è una fuga finché non si dimostra il contrario. Guarda la colonna più importante e chiediti quando viene scritta.
- Una colonna aggiornata dopo l'evento (`stato_cliente`, `data_chiusura`) è una fuga anche se il nome non lo dice: serve il valore com'era allora.

## Metriche

- Classe rara: l'accuratezza premia chi non la trova mai. Con l'1% di frodi, "nessuna frode" ha il 99%. Usa precisione, richiamo e precisione media.
- La ROC AUC resta alta anche quando quasi tutti gli allarmi sono falsi: con una classe rara guarda la precisione media, il cui valore di partenza è la quota di positivi.
- La soglia di decisione viene dai costi, si sceglie sulla validazione ed è parte del modello: versionala.
- Se la probabilità entra in un calcolo (importo atteso, priorità) serve che sia calibrata: soglia su `brier`. Il ricampionamento delle classi la rovina.
- Una differenza piccola è rumore: su mille esempi, 12 indovinati solo dal modello contro 9 solo dalla baseline capitano per caso due volte su tre. `eval-offline.py` lo verifica (`baseline_chance`).
- Controlla le stesse metriche sui sottogruppi che contano (area, canale, persone): la media nasconde quello che va male.

## Addestramento riproducibile

Stessi dati, stesso codice, stesse versioni, stesso seme: stesse predizioni. Si registrano per ogni modello: impronta dei dati, commit, versioni bloccate, parametri, semi (libreria numerica, divisione, modello), commit del file delle metriche. Con calcolo parallelo o GPU l'uguaglianza esatta può mancare: dichiara `repeat_tolerance` prima, non dopo aver visto la differenza (al massimo 0,01 sul punteggio; in una regressione un centesimo della deviazione standard dei risultati). Un seme non si sceglie: se il risultato cambia molto da un seme all'altro, riporta la variazione, non il migliore.

Un file di modello serializzato (`pickle`, `joblib`) esegue codice quando si apre: solo da fonti del progetto, con l'impronta verificata.

## Servizio e deriva

- Le colonne si calcolano con lo **stesso codice** in addestramento e in servizio. Due versioni divergono sempre: prova che, sugli stessi ingressi, diano gli stessi valori.
- Prima in ombra (prevede, non decide), poi su una quota. Il ritorno alla versione precedente, o alla baseline, è provato prima del rilascio.
- Registra ingressi, versione e previsione: senza, la deriva non si misura.
- Tre segnali, nell'ordine in cui arrivano: contratto dei dati violato, distribuzione di ingressi e previsioni cambiata, metriche peggiorate quando maturano i risultati. Per ognuno: soglia, chi viene avvisato, che cosa fa.
- Se le decisioni del modello cambiano i dati futuri (chi viene rifiutato non ha un esito), tieni una piccola quota decisa senza modello, se è lecito e approvato.

Nessun modello va in produzione senza questo monitoraggio. Nessun dato reale esce dagli ambienti autorizzati: campioni, notebook ed esempi nel report compresi.

## Script

```
python "${CLAUDE_PLUGIN_ROOT}/skills/ml-engineering/scripts/data-contract.py" --root "${CLAUDE_PROJECT_DIR}" --data <file.csv> --contract <contratto.yaml>
```

```
python "${CLAUDE_PLUGIN_ROOT}/skills/ml-engineering/scripts/leakage-check.py" --root "${CLAUDE_PROJECT_DIR}" --train <train.csv> --test <test.csv> [--validation <validation.csv>] --target <colonna> [--key <colonna>] [--group <colonna>] [--time <colonna>] [--ignore <colonna>]
```

```
python "${CLAUDE_PLUGIN_ROOT}/skills/ml-engineering/scripts/eval-offline.py" --root "${CLAUDE_PROJECT_DIR}" --predictions <modello.csv> --baseline <baseline.csv> --metrics <metriche.yaml> [--repeat <modello2.csv>]
```

| Comando | Cosa fa | Codici |
|---|---|---|
| `data-contract.py --data F --contract C` | confronta ogni riga con il contratto: tipi, vuoti, unicità, limiti, valori ammessi, colonne | `CONTRACT_VIOLATION` (`fail`); `NULL_AMBIGUOUS`, `TABLE_EMPTY` (`not_run`) |
| `leakage-check.py --train F --test F --target C` | cerca esempi, chiavi e gruppi presenti in due parti, righe successive alla prova, colonne che da sole danno il risultato | `LEAKAGE_SUSPECTED` (`fail`, o avviso); `DATE_UNCLEAR`, `TABLE_EMPTY`, `NOT_ENOUGH_DATA` (`not_run`); `NOT_COMPARED` (avviso, `not_run` se mancano valori); `PREPROCESSING_NOT_CHECKED` (avviso, sempre presente), `COLUMN_NOT_COMPARED` (nota) |
| `eval-offline.py --predictions F --baseline F --metrics M` | calcola le metriche dalle predizioni e le confronta con le soglie e con la baseline | `EVAL_BELOW_THRESHOLD`, `BELOW_BASELINE`, `NOT_REPRODUCIBLE`, `KEY_DUPLICATE` (`fail`); `METRICS_NOT_FIXED` (`fail` se il cambio è dimostrato, altrimenti `not_run`); `BASELINE_NOT_DISTINGUISHED`, `HISTORY_INCOMPLETE`, `EXAMPLES_DIFFER`, `NOT_ENOUGH_DATA`, `TABLE_EMPTY`, `GIT_MISSING` (`not_run`); `METRICS_CHANGED`, `NOT_COMPARED` (avviso) |

Comuni ai tre: `INPUT_INVALID`, `INPUT_NOT_FOUND`, `INPUT_OUTSIDE_ROOT`, `INPUT_UNREADABLE`, `INPUT_TOO_LARGE` (`fail`), `FORMAT_UNSUPPORTED` (`not_run`), `ARGS_INVALID` (`error`). Leggono solo CSV in UTF-8 con intestazione, virgola come separatore e punto per i decimali. `1,5`, `007`, `NaN` e `28/02/2026` non sono numeri né date: il tipo non si indovina. I valori non si mostrano mai, solo colonna, righe e conteggio.

**Contratto**

```yaml
null_text: []                 # testi che valgono vuoto; [] se NULL e NA sono testo
columns:
  cliente: {type: string, unique: true}
  eta: {type: integer, min: 18, max: 120}
  canone: {type: number, min: 0}
  paese: {type: string, allowed: [IT, FR, "NO"]}
  iscritto_il: {type: date, min: "2020-01-01"}
  reddito: {type: number, required: false, max_empty: 0.2}
  abbandono: {type: integer, allowed: [0, 1]}
```

Tipi: `string`, `integer`, `number`, `boolean`, `date`, `datetime`. Una colonna non dichiarata è una violazione.

**`leakage-check.py`**
- `--key` è **una colonna diversa per ogni riga**, e si dà sempre se esiste. Più `--key` si giudicano una per una: `--key negozio` boccia una divisione per data fatta bene. Se l'esempio è negozio più giorno, aggiungi ai file una colonna che li unisce (`N12_2026-03-01`), oppure ometti `--key` e scrivi il motivo nel report. `--time` solo se hai diviso per data, `--group` solo se in produzione arrivano gruppi nuovi: altrove boccerebbero una divisione giusta. Un'opzione che manca dà `NOT_COMPARED`, e il motivo va nel report.
- È un errore ciò che i file dimostrano: chiave o gruppo in due parti, molti più esempi in comune di quanti se ne ripetono dentro la prova, una colonna che dà il risultato senza eccezioni. Ogni `LEAKAGE_SUSPECTED` che resta un avviso va spiegato nel report: una colonna con troppo poche prove (con meno di una ventina di gruppi capita spesso anche su dati giusti), pochi esempi in comune, chiavi uguali solo senza maiuscole o spazi, una colonna con eccezioni fino all'1%, una correlazione con il risultato oltre 0,999.
- Le copie di una riga (classe rara ricampionata) e, con `--group`, le righe che ripetono il risultato fisso della persona non contano come prova contro una colonna.
- `--ignore` è per le colonne che il modello non usa davvero, non per far passare il controllo: ogni colonna ignorata va nel report.
- `pass` vuol dire "nessuna fuga dimostrata dai file". Le trasformazioni calcolate prima della divisione, due colonne che danno il risultato solo insieme e una copia trasformata in modo non lineare non si vedono: rileggi il codice.

**`eval-offline.py`**

```yaml
task: classification          # o regression
classes: ["0", "1"]
positive: "1"                 # la classe che conta trovare
min_examples: 100             # per classe, nella prova: 30 se manca, mai meno di 10
primary: f1                   # deve battere la baseline
over_baseline: 0.02           # di almeno questo
thresholds: {f1: 0.45, average_precision: 0.40, recall: 0.50}
```

- Le predizioni sono CSV con `id`, `expected`, `predicted` e, per `roc_auc`, `average_precision` e `brier`, `score`. Gli esempi devono essere gli stessi nei due file.
- Metriche: `accuracy`, `macro_f1`, `precision`, `recall`, `f1`, `roc_auc`, `average_precision`, `brier`; per una regressione `mae`, `rmse`, `r2`. Per `brier`, `mae` e `rmse` la soglia è un massimo. Serve almeno una tra `recall`, `f1`, `macro_f1` e `average_precision`.
- L'ordine è commit delle metriche, addestramento, predizioni. Lo script cerca, in tutti i rami e nel reflog, un commit più vecchio delle predizioni con lo stesso identico contenuto: rebase, squash e rinomina non danno fastidio, nel clone in cui li hai fatti. Altrimenti dà `METRICS_NOT_FIXED`: `fail` se la storia dimostra che il file è cambiato dopo le predizioni, `not_run` se non si sa (mai in un commit prima, o uno squash visto da un altro clone). Valuta prima di riscrivere la storia; se le soglie non erano fissate, le predizioni si rifanno. `METRICS_CHANGED` dice che il file è cambiato più volte: cambiare una soglia dopo il risultato richiede il motivo nel report e la decisione dell'utente. **Non cambiare ramo finché le predizioni non sono scritte**, nemmeno con l'addestramento in background: lo script guarda dov'era il repository in quel momento. Non si vedono: un commit riscritto con una data finta, un file di predizioni ricopiato (la data diventa nuova), una versione più bassa preparata prima su un altro ramo e unita dopo, un altro file di metriche già in un commit passato a `--metrics`. Nel report scrivi quale file hai usato e il suo commit. In un clone parziale (`--depth`, `--filter`) la storia manca: `HISTORY_INCOMPLETE`.
- `baseline_chance` è la probabilità che un vantaggio così sulla baseline sia un caso, se i due si equivalessero. Da 0,05 in su l'esito è `BASELINE_NOT_DISTINGUISHED`: servono più esempi, non un'altra metrica. Lo stesso codice, senza probabilità, dice che la baseline è bassa per costruzione: cambia la baseline. Per `accuracy` e `recall` è il test binomiale esatto sulle coppie discordi; per le altre ogni esempio pesa quanto sposta la metrica. Per `roc_auc` e `average_precision` non è verificato (`NOT_COMPARED`): calcola tu un intervallo ricampionando gli esempi. Vale per esempi indipendenti: con più righe a persona è ottimista.
- `--repeat` riceve le predizioni di un secondo addestramento uguale. Senza, la riproducibilità non è provata. Lo script non distingue un secondo addestramento da una copia del file.

Se uno script manca o dà `not_run`, dichiaralo nel report: il controllo non è eseguito e non è un successo.
