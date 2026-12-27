---
name: platform-porting
description: Platform porting method of the Agentic Virtual Team - moving software to another operating system, CPU architecture or cloud provider with a per-area checklist, adapters only where behavior really differs, a build and test matrix over every target and a scan for hard-coded paths, shell calls, OS APIs, architecture assumptions and native libraries.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# platform-porting

## Quando usare questa skill

Quando il software deve girare su un altro sistema operativo, un'altra architettura o un altro cloud, o quando un progetto nuovo chiede una build multipiattaforma. La precarica `PlatformPorting`. Il cambio di linguaggio e il cambio di database hanno le loro skill.

Il comportamento si conserva, anche nei bug: un bug trovato si segnala e si corregge solo se l'utente approva. "Funziona sulla mia macchina" non è una prova: vale solo la build con i test eseguita su ogni destinazione.

## Metodo

1. **Destinazioni.** Scrivi la matrice: sistema, versione minima, architettura, versione del runtime. Una destinazione non richiesta non si aggiunge, nemmeno se costa poco.
2. **Inventario.** Esegui `platform-scan.py` con le destinazioni vere e completa con la lista di controllo qui sotto.
3. **Classifica** ogni occorrenza: *da togliere* (esiste una forma portabile), *da isolare* (il comportamento è diverso per natura), *innocua* (con il motivo).
4. **Prima i test.** Un test per ogni differenza che isoli, verde sulla piattaforma di partenza prima di toccare il codice.
5. **Modifica** e riesegui l'inventario: ogni occorrenza rimasta sta nel report con la sua classe.
6. **Matrice di build**: compila e prova su ogni destinazione. Ciò che non si è potuto provare si dichiara.

## Lista di controllo

### Sistema operativo

| Differenza | Che cosa si rompe | Prova |
|---|---|---|
| Maiuscole nei nomi di file | `require('./Utente')` in Node, o `open('Dati.csv')`, con i file `utente.js` e `dati.csv`: va su Windows e macOS, non su Linux. L'`import` di Python controlla le maiuscole ovunque; due file che differiscono solo per le maiuscole si sovrascrivono al contrario | elenco dei file senza doppioni a meno di maiuscole; build su Linux |
| Separatori e unità | `"dati\\x.csv"` su Linux è un solo nome di file | percorso costruito con `pathlib` o `path.join` |
| Nomi vietati e lunghezza | su Windows `aux.txt`, `a:b`, nomi che finiscono con un punto; oltre 260 caratteri senza l'opzione dedicata | creazione di un file con il nome generato più lungo |
| File aperti | Windows non cancella né rinomina un file ancora aperto | test che sostituisce il file mentre un lettore lo tiene aperto |
| Codifica predefinita | in Python prima della 3.15 `open()` su Windows usa la codifica locale, non UTF-8 | lettura di un file con `è` e `€` |
| Fine riga | confronti di testo e impronte dei file cambiano | `.gitattributes`, apertura in binario per le impronte |
| Avvio dei processi | `fork` non esiste su Windows; Python usa `spawn` su Windows e macOS: lo stato globale non si eredita | test che avvia un processo figlio |
| Segnali e arresto | `SIGTERM` su Windows non arriva al programma come su Unix | arresto con lavoro in corso |
| Permessi | bit di esecuzione, `chmod` quasi senza effetto su Windows | esecuzione dello script appena estratto |
| Fusi orari | Windows non ha l'archivio IANA: in Python serve `tzdata` | conversione con `Europe/Rome` a cavallo dell'ora legale |

### Architettura

| Differenza | Che cosa si rompe | Prova |
|---|---|---|
| Dimensione dei tipi | `long` ha 4 byte su Windows a 64 bit, 8 su Linux e macOS | scrittura e lettura di un valore oltre 2^31 |
| `char` senza segno | in C il segno di `char` è diverso tra x86 e ARM su Linux | confronto con un byte oltre 127 |
| Ordine dei byte e allineamento | formati binari letti con la struttura nativa | file di prova creato sulla partenza e letto sulla destinazione |
| Memoria e concorrenza | ARM riordina le scritture più di x86: una gara nascosta diventa visibile | rilevatore di gare e test ripetuti sulla destinazione |
| Virgola mobile | FMA e librerie matematiche diverse cambiano le ultime cifre | tolleranza approvata, non uguaglianza |
| Librerie compilate | manca il pacchetto già compilato per la destinazione | installazione pulita sulla destinazione, senza compilatore |

### Cloud

`service-map.py` dà i servizi equivalenti, non le stesse garanzie. Per ogni servizio controlla consegna e ordine dei messaggi, coerenza delle letture, limiti e quote, identità e permessi, rete. Un servizio senza equivalente è una scelta di architettura: la porti a `CloudPlatformEngineer` "tramite il manager", non la risolvi nel codice.

## Adattatori

Un adattatore serve quando il **comportamento** è diverso, non quando cambia solo il nome di una funzione.

Sbagliato: un'interfaccia `PlatformService` con venti metodi per tre `if`. Oppure rami sparsi, con l'ultimo che prende tutto:

```python
if sys.platform == "win32": ...
else: ...  # Linux? macOS? nessuno lo ha deciso
```

Giusto: la libreria standard dove basta, e un solo modulo per ciò che resta, con ogni destinazione nominata e un errore per le altre.

```python
def blocca(file):
    if sys.platform == "win32":
        return _blocca_windows(file)
    if sys.platform in ("linux", "darwin"):
        return _blocca_unix(file)
    raise NotImplementedError(f"piattaforma non prevista: {sys.platform}")
```

## Quando NON segnalare

- Un percorso di Unix in un file che gira solo in un contenitore Linux (immagine, script d'avvio del contenitore), se il contenitore resta Linux.
- Un nome di architettura usato per scegliere il file da scaricare, se ogni destinazione ha la sua voce.
- `sys.platform` o `process.platform` dentro l'adattatore, con un ramo per ogni destinazione.
- Un testo che somiglia a un percorso ma è una rotta (`/home/ordini`).

## Matrice di build

- Una voce per ogni destinazione, con build e test completi. La configura `CIPipelineEngineer`; in locale esegui solo la tua piattaforma e dichiari le altre.
- L'emulazione (QEMU, Rosetta) prova che il programma parte. Non prova le prestazioni né le gare di concorrenza.
- Una destinazione che fallisce non si esclude dalla matrice: resta rossa finché non è risolta o finché l'utente non rinuncia a quella piattaforma.

## Script

```
python "${CLAUDE_PLUGIN_ROOT}/skills/platform-porting/scripts/platform-scan.py" --root "${CLAUDE_PROJECT_DIR}" --path <cartella> --targets windows,linux,macos,arm64
```

```
python "${CLAUDE_PLUGIN_ROOT}/skills/cloud-platform/scripts/service-map.py" --root "${CLAUDE_PROJECT_DIR}" --service <nome> --from <provider> --to <provider>
```

| Comando | Cosa fa | Codici |
|---|---|---|
| `platform-scan.py --path P --targets T` | cerca nel codice Python, JavaScript e TypeScript ciò che dipende dalla piattaforma | `HARDCODED_PATH`, `SHELL_SPECIFIC`, `OS_API`, `ARCH_SPECIFIC`, `NATIVE_DEPENDENCY` (avvisi, `not_run`: vanno valutati); `PARSER_MISSING`, `PARSE_ERROR`, `FILE_SKIPPED`, `WALK_TRUNCATED`, `NO_FILES` (avvisi, `not_run`); `INPUT_NOT_FOUND`, `INPUT_OUTSIDE_ROOT`, `INPUT_UNREADABLE` (`fail`); `ARGS_INVALID` (`error`) |
| `service-map.py --service S --from P --to P` | servizi equivalenti tra AWS, GCP e Azure | `NO_EQUIVALENT` (avviso); `SERVICE_UNKNOWN` (avviso, `not_run`) |

**`platform-scan.py`**
- Destinazioni ammesse: `windows`, `linux`, `macos`, `x64`, `arm64`. Indica **tutti** i sistemi su cui il programma dovrà girare, anche quello di partenza se resta: un'occorrenza valida su tutti i sistemi indicati non si segnala (`/usr/share` con `linux,macos`). Con sole architetture si segnala tutto.
- `pass` vuol dire "nessuna occorrenza nei file letti". Con occorrenze l'esito è `not_run` anche dopo il porting, se restano negli adattatori: il criterio è che ognuna sia classificata nel report.
- Commenti e docstring non contano. Gli altri linguaggi non si leggono: `not_read` ne dà l'elenco, e lì cerchi tu con `Grep` (`#ifdef _WIN32`, `DllImport`, `__asm__`, `immintrin.h`, `syscall`, `unsafe`).
- File `.sh`, `.bat`, `.ps1`, compilati e assembly si segnalano per il tipo, senza leggerli. `Dockerfile`, `Makefile`, `Jenkinsfile` e gli script senza estensione con `#!` finiscono in `not_read`.
- Non vede: percorsi relativi scritti con `\`, percorsi composti a pezzi, comandi in `package.json` e nelle pipeline, variabili d'ambiente come `HOME`, `open()` senza codifica, moduli nativi delle dipendenze, codice dentro `${...}` nei modelli di JavaScript. Controllali a mano.

Se uno script manca o dà `not_run`, dichiaralo nel report: il controllo non è eseguito, o non è concluso, e non è un successo.
