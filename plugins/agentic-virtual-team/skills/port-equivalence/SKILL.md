---
name: port-equivalence
description: Differential testing method for Agentic Virtual Team ports - run the old and new module on the same anonymized and generated inputs, normalize only what is truly variable, classify every difference and state what was not compared. A failure to run is never equivalence.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# port-equivalence

## Quando usare questa skill

Una volta per wave, quando i task della wave sono finiti e prima dei revisori della wave; di nuovo dopo ogni correzione. La precarica `PortEquivalenceVerifier`. Risponde a una domanda sola: sugli stessi ingressi, il nuovo si comporta come il vecchio? Il rischio non è un falso allarme, è un falso "equivalente": per ogni esito positivo chiediti che cosa non è stato confrontato, e scrivilo.

## Harness

Ogni caso è un file, passato su **stdin** a due comandi dichiarati in `.team-memory/config/project.yaml`. Dalla riga di comando non si passano comandi.

```yaml
porting:
  modules:
    fattura:
      old: [java, -jar, vecchio/fattura.jar]
      new: [node, nuovo/fattura.js]
      sources:                    # il codice di ogni lato: se cambia, i risultati sono vecchi
        old: [vecchio]
        new: [nuovo]
      compare_stderr: false       # facoltativa
      timeout_s: 10               # facoltativa, per una esecuzione, fino a 600
```

- Un comando è una lista, un elemento per argomento: `[node, prove/ordine.js]`, non `node prove/ordine.js`. I comandi girano nella radice del progetto. Dichiara sempre `sources`, con una lista non vuota per lato: senza, si controllano solo i file nominati dai comandi e una libreria modificata dopo il confronto non si vede, perciò il gate della wave non accetta il modulo. Lo script non sa se le cartelle sono quelle giuste: `NOT_COMPARED` ripete che cosa copre l'impronta, controllalo. In `sources` metti le cartelle del codice, non la radice: un file di log o di classificazioni al loro interno farebbe risultare vecchi i risultati. `.git`, `.team-memory`, `node_modules` e `__pycache__` non si contano.
- Un modulo che è una libreria vuole un piccolo programma per lato: legge il caso, chiama la funzione, stampa il risultato in JSON, esce con un codice diverso da zero se la funzione segnala un errore. I due programmi fanno solo questo: niente arrotondamenti, ordinamenti o `catch` che cambino l'esito. Se stanno in una cartella a parte, `sources` nomina comunque il codice del modulo; i programmi, nominati dai comandi, sono già coperti:

```yaml
      old: [java, -cp, "vecchio/build", prove/Vecchio.java]
      new: [node, prove/nuovo.js]
      sources: {old: [vecchio/src, vecchio/build], new: [nuovo/src]}
```

- Un errore si stampa, non si nasconde: tipo e messaggio su stdout, così si confrontano. Altrimenti due errori con motivi diversi sembrano uguali.
- Ciò che il modulo scrive altrove (file, database, code) non si confronta da solo: il programma lo rilegge e lo stampa, oppure lo dichiari non verificato.
- **UTF-8 dai due lati**, stdin e stdout. Python su Windows usa la codifica del sistema: nella lista del comando metti `-X, utf8` subito dopo `python`, altrimenti `Società` arriva come `SocietÃ ` e la differenza non è del modulo. Node usa già UTF-8.
- Su Windows `print` di Python scrive `\r\n` e `console.log` di Node `\n`: in quel caso serve `whitespace: true`.
- Mai dati o servizi di produzione. Un database di prova, orologio e casuale fissi se il codice li accetta, rete sostituita da risposte registrate. Lo stato si ripristina a ogni avvio: ogni caso fa partire il vecchio e il nuovo due volte. Ciò che un comando lascia in esecuzione si chiude quando il comando finisce, tranne un processo che si stacca da solo: su Linux e macOS se apre una propria sessione, su Windows se è avviato con `CREATE_BREAKAWAY_FROM_JOB`. Quello resta in esecuzione: chiudilo tu.

### Decimali tra linguaggi diversi

Python stampa `3.0` e `1e-07`, JavaScript `3` e `1e-7`: stesso valore, testo diverso, e nessuna regola lo copre perché per altri `3` e `3.0` sono tipi diversi. Non arrotondare e non accettare: nei due programmi di prova stampa i campi che **nel vecchio sono decimali** con le cifre minime che identificano il valore, nella stessa forma. Restano numeri JSON, quindi `float_tolerance` vale ancora.

```python
import json, re
from decimal import Decimal

def dec(x):
    return f"@{Decimal(repr(float(x))).normalize():e}"

def show(result):
    print(re.sub(r'"@([^"]+)"', r"\1", json.dumps(result, ensure_ascii=False)))

show({"cliente": "Società", "totale": dec(3.0)})   # {"cliente": "Società", "totale": 3e+0}
```

```js
const dec = x => "@" + (Object.is(x, -0) ? "-0e+0" : x.toExponential());
const show = result => console.log(JSON.stringify(result).replace(/"@([^"]+)"/g, "$1"));

show({ cliente: "Società", totale: dec(3) });      // {"cliente":"Società","totale":3e+0}
```

Il segno `@` serve solo a togliere le virgolette: se un testo vero può cominciare con `@`, scegline un altro. Se nel vecchio un campo è a volte intero e a volte decimale, `dec` nasconde quella differenza: scrivilo nel rapporto.

## Ingressi

Tre fonti, tutte e tre: servono almeno `porting.inputs_per_module` ingressi distinti (200, calibrabile).

1. **Registrati**: ciò che il vecchio ha ricevuto davvero, ripulito con `input-capture.py`.
2. **Generati** da proprietà dell'ingresso (tipi, intervalli, lunghezze), con un seme fisso scritto nel rapporto.
3. **Casi limite**, scelti dalle insidie della coppia di linguaggi: vuoto, zero, negativo, `-0.0`, intero oltre 2^53, molti decimali, testo non ASCII, chiavi mancanti e nulle, liste vuote e con doppioni, date al cambio dell'ora, ingressi che devono fallire.

La registrazione è un file JSONL dentro la radice, una riga `{"input": <testo o JSON>}` per caso. Contiene dati veri: tienila in una cartella che git ignora e chiedi a chi l'ha fornita quando va eliminata. `FOLDER_NOT_IGNORED` dice che la registrazione o la cartella dei casi finirebbe in un commit con `git add -A`: aggiungila a `.gitignore` prima di continuare.

- Email, telefoni, IBAN, codici fiscali, carte e segreti diventano segnaposto; lo stesso valore ha sempre lo stesso. Le email `@example.com`, `.org`, `.net` e sui domini `.test`, `.example`, `.invalid` restano: sono riservati agli esempi, nessuna persona può averne una.
- `secret_keys` elenca le chiavi il cui valore è diventato `***` (o `0`, se era un numero), con il conteggio. Leggilo: una chiave innocua dal nome sospetto (`authorization_amount`, `mysql_args`) perde il suo valore, e quel campo va provato con casi generati.
- **Un segnaposto non è un valore valido.** `IBAN-1` fa prendere a entrambi il ramo dell'errore: per i campi con un controllo di validità aggiungi casi generati con valori sintetici validi.
- Nomi, indirizzi, testo codificato e segreti senza un nome accanto (per esempio `["mysql", "-pX"]`) non si riconoscono: leggi i casi prima di usarli.

Non togliere mai un caso perché dà una differenza: si classifica. Se un ingresso è sbagliato, scrivi nel rapporto quale hai tolto e perché: lo script non se ne accorge.

## Normalizzazione

Ogni regola toglie qualcosa dal confronto. Parti senza regole, guarda le differenze, aggiungi la regola più stretta che le spiega.

```yaml
timestamps: [/creato]         # percorsi JSON (* vale ogni elemento o chiave), oppure true per tutta l'uscita
uuids: true
unordered: [/righe]           # solo dove il vecchio non garantisce l'ordine; / è la radice
float_tolerance: true         # true usa porting.float_tolerance (relativa), oppure un numero fino a 0.001
whitespace: true              # spazi a fine riga e fine riga; in un JSON gli spazi tra gli elementi
```

| Regola | Che cosa resta nel confronto |
|---|---|
| `timestamps` | forma, numero di decimali e fuso; con un percorso anche gli istanti Unix di 10 o 13 cifre. Una data senza ora non si tocca |
| `uuids` | le ripetizioni: `a, a` contro `b, c` è una differenza (non con `unordered`). L'identificativo di soli zeri non si tocca |
| `unordered` | il numero di volte di ogni elemento |
| `float_tolerance` | tutto, tranne coppie di numeri JSON entrambi con virgola o esponente. `1` e `1.0`, `-0.0` e `0.0`, interi grandi e numeri tra virgolette restano diversi. `NaN` è uguale solo a `NaN` |
| `whitespace`, uscita di testo | spazi iniziali e in mezzo alla riga. Un numero allineato con spazi è testo |
| `whitespace`, uscita che è un oggetto o una lista JSON | spazi dentro le stringhe. Rientri, spazi tra gli elementi e ordine delle chiavi non contano: se il formato del file è parte del contratto, non usarla |

- Sbagliato: `timestamps: true` su un modulo che calcola scadenze. Giusto: solo il percorso dell'ora di creazione.
- Sbagliato: `unordered` su un elenco che il vecchio ordina. L'ordine è comportamento.
- Con gli importi la tolleranza nasconde i centesimi sui totali grandi: `1e-9` relativo su dieci miliardi sono 10 unità. Per il denaro non usarla.
- `unordered`, `float_tolerance`, `whitespace` e i percorsi fanno leggere l'uscita come JSON: l'ordine delle chiavi non conta più. Se l'uscita non è JSON, percorsi e tolleranza non valgono e si confronta il testo.
- Le chiavi JSON non si normalizzano mai: un UUID usato come chiave rende il vecchio instabile. Fai stampare al programma di prova una lista di coppie.
- Un orario o un UUID che si ripete a ogni avvio si confronta anche se una regola lo toglie, posto per posto. Se da un lato è fisso e dall'altro cambia, o è fisso ma diverso o in un altro campo, il caso non è confrontabile e l'esito è `not_run`. Eccezione: dentro una lista `unordered` si confronta per campo ma non per elemento, quindi due valori scambiati tra due righe non si vedono; un avviso lo dice. Rendi fissi ora e casuale dai due lati, oppure togli la regola da quel valore: la differenza si vede e si classifica.
- Un orario che cambia a ogni avvio da tutti e due i lati deve essere la stessa ora: oltre un minuto di distanza, più la durata delle esecuzioni (ora locale contro UTC, scadenza al posto della creazione), il caso non è confrontabile. Sotto quella soglia la differenza non si vede, e su una macchina in UTC ora locale e UTC coincidono: esegui il confronto su una macchina con un altro fuso, o dichiaralo nel rapporto.
- `sum()` di Python 3.12 e successivi compensa gli arrotondamenti, una somma semplice in un altro linguaggio no: le ultime cifre cambiano. È una differenza vera: usa `float_tolerance` sul percorso, o porta anche la compensazione.

## Esecuzione

```
python "${CLAUDE_PLUGIN_ROOT}/skills/port-equivalence/scripts/input-capture.py" --root "${CLAUDE_PROJECT_DIR}" --source <registrazione.jsonl> --out <cartella-dei-casi>
```

```
python "${CLAUDE_PLUGIN_ROOT}/skills/port-equivalence/scripts/diff-harness.py" --root "${CLAUDE_PROJECT_DIR}" --module <modulo> --inputs <cartella-dei-casi> --normalize <regole.yaml>
```

Quattro avvii per caso: con 200 casi conta alcuni minuti e avvialo in background. Oltre 30 minuti si ferma (`AVT_CHECK_TIMEOUT_S`, in secondi, lo cambia). I risultati vanno in `.team-memory/stato/porting/<modulo>.json`, fuori da git. Non modificarli mai a mano: il rapporto ricalcola ogni caso e rifiuta un file incoerente, ma una modifica coerente si scopre solo rieseguendo il confronto.

Come leggere gli esiti che non sono `pass`:

- `RUN_FAILED` con "il nuovo fallisce in tutti i casi": quasi mai è una differenza da classificare. Prova il comando a mano con un caso.
- `RUN_FAILED` con `not_run`: il vecchio non riesce in nessun caso, o non finisce in alcuni. Di solito manca una dipendenza: prova il comando a mano con un caso.
- `OLD_NOT_STABLE`: il vecchio cambia uscita sullo stesso ingresso. Trova che cosa varia (ora, casuale, stato lasciato da un avvio) e fermalo; la regola di normalizzazione è la seconda scelta.
- `NOT_COMPARED` con casi non confrontabili: il messaggio dice il motivo. Il più comune: i due lati falliscono senza scrivere nulla su stdout. Stampa l'errore, o usa `compare_stderr`.
- `INPUT_NOT_EXERCISED`: uscita sempre uguale o vuota. Il comando non legge stdin, o stampa l'aiuto.

## Classificazione

Per ogni differenza trova la causa nel codice, non solo il sintomo. Casi con la stessa causa stanno nella stessa voce.

Un caso può avere più differenze: `where` è la prima, `count` dice quante sono, `others` elenca il posto di altre cinque (`…` se non bastano). La classe vale per il caso intero, quindi guardale tutte prima di sceglierla: se una è un bug, il caso è `bug nel nuovo`. Sul testo si contano le righe, e una riga in più può spostarne altre. Un valore che può essere un segreto non si mostra: leggilo eseguendo i due comandi, e non copiarlo nel rapporto.

| Classe | Quando | Esito |
|---|---|---|
| `bug nel nuovo` | il nuovo non fa ciò che fa il vecchio: è il caso normale | sempre `fail`; diventa un rilievo `critical` (dati, denaro, sicurezza) o `important` e torna a chi ha portato il modulo |
| `bug del vecchio conservato` | il vecchio sbaglia e il nuovo sbaglia uguale: le uscite **sono uguali** | nota nel rapporto. Se le uscite sono diverse il bug non è conservato |
| `accettata` | l'utente vuole il comportamento nuovo, anche se corregge un bug | passa solo con la sua approvazione |

"Il nuovo è più corretto" non basta: chi usa il modulo può dipendere dal bug. Lo decide l'utente. Nel dubbio la classe è `bug nel nuovo`.

Scrivi le classificazioni in `.team-memory/stato/porting/<modulo>.classi.yaml`, accanto ai risultati: è lì che le cerca il gate della wave (`EQUIVALENCE_NOT_PROVEN` se il rapporto non è `pass`).

```yaml
module: fattura
differences:
  - cases: [case-0003.json, case-0017.json]
    class: bug nel nuovo
    reason: "arrotonda la metà per eccesso, il vecchio al pari (nuovo/fattura.js:12)"
  - cases: [case-0040.json]
    class: accettata
    reason: "messaggio d'errore tradotto"
    approval: APR-0007
```

```
python "${CLAUDE_PLUGIN_ROOT}/skills/port-equivalence/scripts/diff-report.py" --root "${CLAUDE_PROJECT_DIR}" --results .team-memory/stato/porting/<modulo>.json --classification .team-memory/stato/porting/<modulo>.classi.yaml
```

Per una differenza accettata lancia prima il comando senza `approval`: `approval_lines` contiene la riga `accept difference: <modulo> sha256:<impronta>`. Riportala identica nel tuo rapporto, con ciò che `approval_differences` elenca accanto: vecchia e nuova uscita, `count` e **tutte** le altre differenze di ogni caso. L'impronta copre l'uscita intera, quindi un sì vale anche per quelle: se `others` finisce con `…`, esegui i due comandi e completa l'elenco. `ProjectReporter` la mette da sola su una riga nella domanda di un'`APR` di tipo `action`. Tu non crei e non registri approvazioni. L'impronta copre insieme tutti i casi che citano la stessa `APR`: se un'uscita o l'elenco cambia, serve un sì nuovo. Finché l'impronta è la stessa il sì resta valido, anche dopo un commit. Un nuovo che non finisce non ha un'uscita da accettare: può essere solo `bug nel nuovo`.

Il sì vale per ciò che l'utente vede. Una differenza non si può accettare (`CLASSIFICATION_INVALID`, con il motivo) se nello stesso caso:

- il nuovo, ripetuto, dà un'altra uscita o non finisce;
- una regola nasconde un valore fisso che tra i due lati è diverso o sta in un altro posto;
- un orario che cambia a ogni avvio non è la stessa ora dai due lati.

Togli la regola da quel valore. In un'uscita di testo una regola vale per tutta l'uscita, e una riga in più sposta gli orari: rendi fissi ora e casuale nei due programmi, o fai stampare JSON.

## Rapporto

1. Esito, comandi, numero di casi per fonte, seme dei generati.
2. Differenze per causa: classe, un caso di esempio con vecchia e nuova uscita, file e riga. Per quelle da accettare, tutte le differenze di ogni caso.
3. **Non confrontato**: tutti i messaggi `NOT_COMPARED`, `FEW_INPUTS` e `FILE_SKIPPED`, più ciò che sai tu (effetti su file e database, percorsi del codice senza un caso, concorrenza, prestazioni).
4. Regole usate, con il motivo di ognuna. Se un avviso dice che una regola copre una differenza stabile del vecchio, spiega perché è innocua.

`pass` vuol dire "nessuna differenza nei casi eseguiti, per ciò che è stato confrontato", non "equivalente".

## Script

| Comando | Cosa fa | Codici |
|---|---|---|
| `input-capture.py --source F --out D` | ripulisce una registrazione e scrive un file per caso; `D` è nuova o vuota | `PII_NOT_REMOVED`, `INPUT_INVALID`, `OUTPUT_EXISTS`, `INPUT_TOO_LARGE`, `INPUT_NOT_FOUND`, `INPUT_OUTSIDE_ROOT` (`fail`, non scrive nulla); `NO_FILES` (`not_run`); `NAMES_NOT_CHECKED`, `FOLDER_NOT_IGNORED` (avvisi); `FIELDS_IGNORED` (nota) |
| `diff-harness.py --module M --inputs D [--normalize R]` | esegue i casi, confronta stdout e codice d'uscita, scrive i risultati | `OUTPUT_DIFFERS`, `RUN_FAILED` se è il nuovo (`fail`); `RUN_FAILED` se è il vecchio, `OLD_NOT_STABLE`, `INPUT_NOT_EXERCISED`, `RUN_INCOMPLETE`, `RESULT_STALE`, `NO_FILES`, `NO_CHECKS_CONFIGURED`, `TOOL_NOT_INSTALLED` (`not_run`); `FEW_INPUTS`, `NOT_COMPARED`, `FILE_SKIPPED`, `FOLDER_NOT_IGNORED` (avvisi; `not_run` se un caso non si può leggere o confrontare); `CONFIG_INVALID`, `ARGS_INVALID` (`error`) |
| `diff-report.py --results F [--classification C]` | ricalcola l'esito con le classificazioni | `DIFFERENCE_OPEN`, `PORT_BUG`, `CLASSIFICATION_INVALID`, `APPROVAL_NOT_FOUND`, `APPROVAL_PENDING`, `APPROVAL_NEGATIVE`, `APPROVAL_MISMATCH`, `INPUT_INVALID` (`fail`); `RESULT_STALE` e i `not_run` di `diff-harness.py`; `DIFFERENCE_ACCEPTED`, `CLASSIFICATION_UNUSED` (avvisi); `OLD_BUG_PRESERVED` (nota) |

- Limiti: 5000 casi, 5 MiB per ingresso, 2 MiB per uscita. Un'uscita più lunga non si confronta e l'esito non è `pass`: stampa meno, o un'impronta per blocco.
- Un file dei casi il cui nome comincia con un punto non è un caso.
- Un `not_run` o un `error` non è un successo: dichiaralo nel rapporto e fai a mano almeno i casi limite.
