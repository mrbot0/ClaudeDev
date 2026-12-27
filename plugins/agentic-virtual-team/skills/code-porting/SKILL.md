---
name: code-porting
description: Method the Agentic Virtual Team follows to translate code between programming languages without changing behavior - semantic traps, characterization tests first, idiomatic target code, source bugs preserved and reported - with per-pair references and checks for missing symbols and changed interfaces.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# code-porting

## Quando usare questa skill

Quando traduci un modulo da un linguaggio a un altro. La precarica `CodePorting`. Il flusso del task (lettura, prenotazione dei file, report) è in `dev-tracking`; l'ordine dei moduli e i criteri di equivalenza li decide il piano di porting.

## Principi

1. **Il comportamento si conserva, anche nei bug.** Chi usa il sistema può contarci.
2. **Prima i test, poi il codice.** Un test di caratterizzazione vale solo se è passato **sul sorgente**.
3. **L'equivalenza decide.** Tradotto e compilato non vuol dire portato.
4. **Idiomatico nella destinazione**, purché il risultato sia lo stesso.
5. **Una cosa alla volta.** Niente funzioni nuove, ottimizzazioni o pulizie nello stesso task.

## 1. Insidie semantiche

Prima di tradurre, leggi il modulo cercando queste dieci cose e scrivi l'elenco di quelle presenti, con file e riga. Poi apri il riferimento della coppia: dice che cosa cambia davvero.

| Insidia | Dove si nasconde | Esempio |
|---|---|---|
| Divisione intera e resto | pagine, quote, indici | `-7 // 2` è -4 in Python, -3 in Go e Java |
| Arrotondamento | importi, percentuali | 2.5 diventa 2 in Python e C#, 3 con `Math.round` di Java |
| Decimali | totali, confronti | 1.0 e 1.00 sono uguali in C#, diversi per `BigDecimal.equals` |
| Misura degli interi | contatori, codici, impronte | in Python crescono, in Java e Go vanno a capo, in JavaScript oltre 2^53 perdono precisione |
| Testo e codifica | lunghezze, tagli, ordinamenti | `è` è 1 carattere o 2 byte |
| Valori assenti | campi facoltativi, chiavi di mappa | errore, `null` o zero secondo il linguaggio |
| Errori | cicli con effetti, chiusura delle risorse | l'eccezione ferma il ciclo, l'errore ignorato no |
| Ordine delle collezioni | uscite, impronte, primo elemento | garantito in Python, casuale in Go |
| Date e fusi | scadenze, giornate, mezzanotte | data senza fuso letta come UTC |
| Concorrenza | stato condiviso, cache | protetto dal GIL, non dalle goroutine |

Un'insidia presente senza un test che la copre blocca il task. Un'insidia assente non si elenca.

## 2. Test di caratterizzazione

1. Se il sorgente ha i test, portali per primi. Un test che non si può portare (prova un dettaglio interno) si sostituisce con uno sul comportamento, e si dichiara.
2. Se non li ha, scrivili sul sorgente: esegui, prendi il risultato vero, fissalo. Il risultato atteso non si deduce leggendo il codice.
3. Copri casi normali, confini, ogni insidia trovata, ogni ramo di errore: tipo di errore e testo, se qualcuno lo legge.
4. Eseguili sulla destinazione vuota: devono fallire. Poi traduci (`tdd-cycle`).

Sbagliato: `assert arrotonda(2.5) == 3`, perché "si arrotonda così". Giusto: il sorgente dà 2, il test pretende 2.

Se il sorgente non si può eseguire, chiudi con `NEEDS_CONTEXT`: i valori attesi non si inventano.

## 3. Traduzione

- Traduci per **funzioni e responsabilità**, non riga per riga. Il confine del modulo e l'interfaccia pubblica restano quelli.
- Una libreria si sostituisce con quella standard della destinazione se fa la stessa cosa **sui casi provati**. Una dipendenza nuova la chiedi "tramite il manager".
- Un costrutto senza equivalente si isola in una funzione con il suo test, e non si sparge nel codice.
- I nomi seguono lo stile della destinazione: `load_user` diventa `loadUser` senza dichiararlo. Un nome cambiato di proposito si dichiara (sezione 5).
- Per cicli e ricorsioni vale `induction-method`: gli estremi cambiano tra linguaggi con indici da 0 e da 1.

| Costrutto del sorgente | Sbagliato | Giusto |
|---|---|---|
| Codice che sembra morto | non portarlo in silenzio | cerca chi lo usa; se la prova c'è, segnalalo e chiedi |
| Commento "FIXME: non funziona" | sistemarlo | portarlo com'è, con il test che fissa il difetto |
| `try` che ignora l'errore | aggiungere un errore nuovo | ignorarlo ancora, e segnalarlo |
| Numero scritto nel codice | leggerlo dalla configurazione | una costante con un nome, stesso valore |

**Che cosa non è un cambio di comportamento**, e non va segnalato: nomi interni, struttura dei file, tempi di esecuzione dentro le soglie, testo dei log che nessuno legge, indirizzi e identificativi casuali.

## 4. Bug del sorgente

1. Conservalo. Scrivi un test che lo fissa, con un nome che lo dice: `test_sconto_doppio_sui_resi_conservato`.
2. Riportalo nella sezione `Dubbi` del report: file e riga, ingresso, risultato attuale, risultato che ti aspetteresti, chi ne risente.
3. La correzione è un altro task, dopo l'approvazione dell'utente e **dopo** l'equivalenza: prima renderebbe il confronto illeggibile.

Eccezione da portare subito all'utente (`NEEDS_CONTEXT`): il bug espone dati o permette un accesso non dovuto. Conservarlo o no lo decide lui, non tu.

## 5. Controlli

L'indice deve essere aggiornato dopo le tue modifiche:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/context-pack/scripts/repo-index.py" --root "${CLAUDE_PROJECT_DIR}" build --incremental
```

**Nomi.** Che cosa del sorgente non ha un corrispondente:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/code-porting/scripts/port-map.py" --root "${CLAUDE_PROJECT_DIR}" --source <cartella-o-file> --target <cartella-o-file> --renames <rinomine.yaml>
```

`--renames` è facoltativo. È un file YAML nella radice del progetto, una riga per nome cambiato di proposito:

```yaml
load: fetchAll
util.py:run: avvio.js:start             # se il nome è in più moduli: file relativo alla cartella
legacy/a.py:run: src/b.js:run           # oppure relativo alla radice del progetto
```

Lo stesso file vale per tutto il porting: se `--source` è un solo file, le righe che riguardano altri file danno `RENAME_IGNORED` e non contano.

- I nomi identici si abbinano per primi, poi quelli uguali tra stili. Resta da dichiarare solo ciò che è ancora doppio: l'avviso scrive la riga da copiare.
- Una funzione non corrisponde a un `interface` o a un `type`; una classe sì.
- Un nome importato e riesportato conta una volta, dove è definito. Con un altro nome, o da un pacchetto esterno, conta da solo.

- Cambiare il nome di un simbolo **pubblico** cambia l'interfaccia: serve l'approvazione dell'utente, oltre alla riga nel file.
- Passa la cartella del codice, senza i test: i nomi dei test non hanno un gemello.
- Confronta funzioni, classi ed export di primo livello. **Non** vede i metodi di una classe né il contenuto: un metodo dimenticato passa. Quelli li controlli tu, classe per classe.
- Una variabile di modulo Python assente è solo un avviso, se non è in `__all__`: un `logger` non è interfaccia, una costante usata da altri sì.

**Interfaccia.** Due contratti OpenAPI, oppure due cartelle Python:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/code-porting/scripts/api-surface-diff.py" --root "${CLAUDE_PROJECT_DIR}" --old <vecchio> --new <nuovo>
```

- Per un servizio HTTP confronta i contratti qualunque sia il linguaggio: è il controllo più utile che hai.
La regola è una: ciò che lo script riconosce lo giudica; il resto, se è **uguale** va bene, se è diverso dà `SIGNATURE_NOT_CHECKED` e `not_run`.

| | Giudicato (`fail` se rompe) | Solo uguaglianza | Non guardato |
|---|---|---|---|
| Contratti | operazioni, `servers`, parametri, campi, tipi, `required`, valori tolti alla richiesta, corpo delle risposte, anche di errore | ogni altra chiave: limiti, `pattern`, `format`, `default`, `additionalProperties`, `oneOf`, `explode`, valori nuovi di `enum`, intestazioni e risposte di errore tolte, `security`, `webhooks` | descrizioni, esempi, `operationId`, `tags`, `x-*` |
| Python | parametri, metodi, membri delle basi trovate nella cartella, metodi speciali anche assegnati, costruttori, campi delle dataclass, setter, metodi astratti | altri decoratori, opzioni di `@dataclass`, basi non trovate, espressioni assegnate a un nome, definizioni in più rami, `__getattr__`, `__all__` calcolato | attributi di istanza (`self.x` nei metodi), corpo |

- Decoratore, valore predefinito o espressione uguali valgono solo se è uguale, corpo compreso, anche ciò che citano nella cartella: se è cambiato, l'avviso dice quale nome. Leggi quella definizione e scrivi se la firma cambia.
- Un import di `__init__.py`, anche `import *`, si segue fino alla definizione dentro la cartella. Lo stesso import da un altro pacchetto è uguale; un import relativo che non si trova no: passa la cartella che contiene tutto il pacchetto.
- Annotazioni, tipo di ritorno e valore di una costante cambiati sono un avviso; così un nome uscito da `__all__` ma ancora definito.
- **Attributi di istanza**: lo script lo ricorda con una nota, anche con `pass`. Confrontali a mano, classe per classe.
- Tra linguaggi diversi le firme non si confrontano: `not_run`.

**Compilatore e test** della destinazione: `run-checks.py` (`deterministic-checks`).

### Come leggere gli esiti

| Esito | Che cosa vuol dire | Che cosa fai |
|---|---|---|
| `SYMBOL_NOT_PORTED` (errore) | tutto è stato letto e il nome non c'è | lo porti, o dichiari la rinomina; se non va portato, chiedi |
| `SYMBOL_AMBIGUOUS` | più nomi equivalenti, come due `run` in moduli diversi | copia la riga dell'avviso in `--renames`, una per coppia; lo script non sceglie |
| `EXPORT_NOT_READ`, `PARSER_MISSING` | nomi o file non letti: ogni file di testo che non è dati, documento o stile; assegnazioni a `window.`, `globalThis.`, `global.`, `self.` | tabella a mano dei nomi, allegata al report |
| `FILE_SKIPPED` | file con errori; oppure l'elenco di `Makefile`, `Dockerfile`, `.html`, `.in` e modelli, che non cambia l'esito | se contengono codice o nomi da portare, leggili a mano |
| `NO_SYMBOLS` | niente da confrontare, o un file JavaScript senza `export` né `import` (nella destinazione non cambia l'esito) | se crea nomi globali, elencali a mano |
| `EXTRA_PUBLIC_SYMBOL` | nome pubblico in più | rendilo privato, o spiega perché serve |
| `API_SIGNATURE_CHANGED`, `API_REMOVED` (errore) | chi chiama se ne accorge | correggi; se è voluto serve l'approvazione dell'utente |
| `SIGNATURE_NOT_CHECKED` | una differenza che lo script non sa giudicare, o una firma non trovata | leggi i due punti e scrivi l'esito nel report |

Un errore che resta aperto perché l'utente lo ha approvato si riporta con l'ID dell'approvazione: l'esito dello script resta `fail`, non si aggira.

## 6. Report

Oltre alle sezioni di `dev-tracking`:

- **Insidie**: tabella insidia, riga del sorgente, test che la copre.
- **Scelte di traduzione** non ovvie: costrutto, scelta, che cosa è stato conservato. Al massimo una riga ciascuna.
- **Bug conservati**, con il nome del test.
- **Non controllato**: ogni `not_run`, ogni nome verificato a mano, ciò che non hai potuto eseguire.

## Riferimenti

Carica **solo** quello della tua coppia.

- `references/python-to-go.md`
- `references/java-to-kotlin.md`
- `references/csharp-to-java.md`
- `references/cobol-to-java.md`
- `references/js-to-ts.md`
- `references/vb6-to-csharp.md`
- `references/generic-pair.md`: ogni altra coppia. Riempi la tabella prima di tradurre.

Una coppia al contrario (da Go a Python) usa il modello generico, con la tabella dell'altra come punto di partenza.

## Script

| Comando | Cosa fa | Codici |
|---|---|---|
| `port-map.py --source S --target T [--renames F]` | nomi pubblici senza corrispondente, resi uguali tra stili | `SYMBOL_NOT_PORTED` (`fail`; avviso se la destinazione non è letta tutta, o per una variabile Python), `RENAME_INVALID` (`fail`), `EXTRA_PUBLIC_SYMBOL`, `RENAME_IGNORED` (avvisi), `SYMBOL_AMBIGUOUS`, `EXPORT_NOT_READ`, `PARSER_MISSING`, `FILE_SKIPPED`, `SYMLINK_SKIPPED`, `NO_FILES`, `NO_SYMBOLS` (avvisi, `not_run`; non `FILE_SKIPPED` dei modelli né `NO_SYMBOLS` di un file della destinazione), `INDEX_STALE` (`not_run`), `INPUT_INVALID` e gli altri codici dei file in ingresso (`fail`) |
| `api-surface-diff.py --old O --new N` | firme di due cartelle Python, o due contratti OpenAPI | `API_REMOVED`, `API_SIGNATURE_CHANGED` (`fail`; avviso per annotazioni, tipo di ritorno, costanti, parametri facoltativi nuovi e variabili), `API_ADDED` (avviso), `SIGNATURE_NOT_CHECKED` (nota per gli attributi di istanza), `PARSER_MISSING`, `FILE_SKIPPED`, `SYMLINK_SKIPPED`, `NO_FILES`, `NO_SYMBOLS`, `EXTERNAL_REF_PRESENT`, `NO_OPERATIONS` (avvisi, `not_run`; non `FILE_SKIPPED` dei modelli), `CONTRACT_INVALID`, `INPUT_TOO_LARGE` (`fail`) |

Se uno script manca o dà `not_run`, dichiaralo nel report e fai il controllo a mano: non è un successo.
