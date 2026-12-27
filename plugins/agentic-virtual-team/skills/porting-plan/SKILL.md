---
name: porting-plan
description: How the Agentic Virtual Team plans a port - source and target in the same project root, module order from the import graph, strategy (by module or by vertical slice), characterization tests before translation, equivalence criteria per module and the hand-off to the wave planner.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# porting-plan

## Quando usare questa skill

Quando si sposta un sistema esistente su un altro linguaggio, un'altra piattaforma o un altro database, dopo l'approvazione dell'architettura di destinazione e prima delle wave. La usa `PortingLead`. Il modo di tradurre un modulo è in `code-porting`; il formato del piano di assegnazione è in `lead-planning`.

## 1. Prima di pianificare

| Serve | Se manca |
|---|---|
| Sorgente e destinazione in **due cartelle distinte dentro la radice** del progetto | Un sorgente esterno si copia prima, tramite il manager. La copia non si modifica: è il termine di paragone. |
| Architettura di destinazione approvata, con la mappa dei componenti | `NEEDS_CONTEXT` |
| Un modo per eseguire il sorgente | Senza, non c'è equivalenza da provare: `NEEDS_CONTEXT`, e la scelta è dell'utente |
| Indice del codice aggiornato | Rigeneralo (`context-pack`) |

```
python "${CLAUDE_PLUGIN_ROOT}/skills/context-pack/scripts/repo-index.py" --root "${CLAUDE_PROJECT_DIR}" build --incremental
```

Non restringere l'indice con `--paths` alla sola cartella del sorgente: gli script di porting pretendono che descriva tutto il progetto.

## 2. Ordine dei moduli

```
python "${CLAUDE_PLUGIN_ROOT}/skills/porting-plan/scripts/module-order.py" --root "${CLAUDE_PROJECT_DIR}" --path <cartella-sorgente>
```

`levels` è un elenco di livelli: i moduli di un livello dipendono solo dai livelli precedenti. Ogni voce ha `modules` (i file), `cycle` e, se il ciclo passa da fuori, `outside`.

- **Stesso livello**: si possono portare in parallelo, se i file di destinazione sono disgiunti.
- **`cycle: true`**: un solo gruppo, nella stessa wave e con un solo agente. Non spezzare il ciclo durante il porting: è una rifattorizzazione, si fa prima sul sorgente o dopo sulla destinazione, con i test verdi.
- **`DEPENDENCY_OUTSIDE`**: il sorgente usa file fuori dalla cartella. Decidi se fanno parte del porting; altrimenti serve un adattatore, che è un task.
- **`DEPENDENCY_LOCAL_NAME`** (nota): un file locale ha il nome di un modulo della libreria standard, come `queue.py`. Lo script lo collega a chi lo importa da accanto o da sotto. Dentro un pacchetto Python 3 l'import può invece prendere la libreria standard: se nasce un ciclo che non ti aspetti, controlla qui.

L'ordine è un vincolo sulle dipendenze, non una priorità. Dentro un livello vengono prima i moduli con più rischio: calcoli, date, codifiche, concorrenza. Un errore di metodo si scopre presto e costa poco.

### Quando l'esito è `not_run`

L'ordine riguarda solo la parte letta. Non usarlo com'è:

| Avviso | Che cosa fai |
|---|---|
| `PARSER_MISSING` | Si leggono solo Python, JavaScript e TypeScript. Ogni altro file di testo che non è dati, documento o stile è in `unread`. Ricava le dipendenze a mano (`import`, `using`, `CALL`, file di progetto) e scrivi nel piano "ordine ricavato a mano". |
| `IMPORTS_NOT_CHECKED` | Risolvi uno per uno gli import elencati, compresi quelli verso `build/`, che l'indice esclude. Ognuno può spostare un modulo. |
| `FILE_SKIPPED` | Il file ha errori o sta in una cartella esclusa. Un errore di sintassi su un sorgente Python 2 è normale: dipendenze a mano. `Makefile`, `Dockerfile`, `Jenkinsfile`, `.html`, `.in` e modelli sono solo elencati, anche in `unread`: l'esito non cambia, guarda se vanno portati. |
| `INDEX_STALE` | Rigenera l'indice e ripeti. |

Le dipendenze che nessun import mostra non compaiono mai, nemmeno con `pass`: import calcolati, `new Worker(new URL(...))`, alias di JavaScript non dichiarati in `tsconfig.json` o `package.json`, registri di plugin, code, tabelle condivise, file scritti da uno e letti da un altro. Cercale nei documenti e chiedi a `ContextKnowledge`.

## 3. Strategia

| | A moduli, dal più indipendente | A fette verticali |
|---|---|---|
| Come | si segue `levels` | un flusso completo alla volta, dall'ingresso ai dati |
| Quando | librerie, elaborazioni a lotti, sistemi che si sostituiscono in un colpo | servizi e applicazioni in uso, che si sostituiscono poco per volta |
| Primo valore visibile | tardi | presto |
| Costo in più | nessuno | un adattatore tra vecchio e nuovo finché convivono |
| Rischio | integrazione alla fine | dati scritti da due sistemi |

Regole per scegliere:
- Se il sorgente deve restare in uso durante il porting, fette verticali.
- Se il grafo ha un ciclo che comprende oltre metà dei moduli, le fette non si separano: a moduli.
- Se non è netto, a moduli: non richiede codice provvisorio.

Anche in una fetta l'ordine interno è quello di `levels`. La scelta e il motivo si registrano come decisione (`rulings`); se cambia tempi o rischi per l'utente, decide l'utente.

Sbagliato: "fette verticali perché è più moderno". Giusto: "fette verticali: il sistema resta in uso per sei mesi; l'adattatore è nella wave 1".

## 4. Prima wave: la rete di sicurezza

La prima wave contiene, prima di ogni traduzione:

1. **Test di caratterizzazione sul sorgente** per i moduli che non ne hanno. Si eseguono sul sorgente e fissano ciò che fa, giusto o sbagliato che sia.
2. **Avvio del vecchio e del nuovo** con lo stesso ingresso, per `PortEquivalenceVerifier`.
3. **Scheletro della destinazione**: build, test e controlli attivi con un modulo vuoto.

Un modulo senza test nel sorgente non entra in una wave di traduzione.

## 5. Criteri di equivalenza per modulo

Per ogni modulo, o gruppo, scrivi nel piano:

```markdown
### ordini
- Sorgente: `legacy/ordini.py` · Destinazione: `src/ordini/`
- Livello 2, dopo `util` e `clienti`
- Ingressi: 200 ordini di prova anonimizzati, più i casi limite (sconto 100%, valuta senza decimali)
- Si confronta: uscita JSON e codice di uscita
- Si normalizza: solo il campo `generato_il`
- Insidie note: arrotondamento al pari, ordine delle righe
- Bug conosciuti da conservare: sconto applicato due volte sui resi (segnalato all'utente)
```

- Ogni normalizzazione ha un motivo. "Ordine delle righe" si normalizza solo se nessuno legge quell'ordine.
- Una differenza si accetta solo con l'approvazione dell'utente. Tu prepari la domanda, non la risposta.
- Nessun modulo è "troppo semplice" per il controllo. I moduli semplici hanno pochi casi, non zero.

## 6. Consegna al `WavePlanner`

Scrivi `.team-memory/progetto/architettura/piano-porting.md` con: strategia e motivo, ordine dei gruppi, criteri per modulo, che cosa è stato ricavato a mano, dipendenze fuori dalla cartella, domande aperte.

Vincoli da scrivere per le wave:
- una o più wave per gruppo; un ciclo sta in una wave sola;
- un gruppo parte quando quelli da cui dipende hanno superato l'equivalenza, non quando sono solo tradotti;
- in ogni wave `PortEquivalenceVerifier` è l'ultimo passo prima dei revisori;
- ogni file di wave dichiara `port_modules`: i nomi dei moduli come saranno in `porting.modules`, `[]` se non ne porta;
- il sorgente resta congelato. Una correzione urgente sul vecchio si riporta anche nel nuovo, con un task suo.

Chi assegnare: `CodePorting` per il linguaggio, `PlatformPorting` per sistema operativo, architettura hardware o cloud, `DatabasePorting` per schema, query e dati. Se cambiano insieme linguaggio e database, sono due porting in fila: si cambia una cosa alla volta, o una differenza non si sa a chi attribuirla.

Tipo di compito: `implement_with_design` se il modulo ha insidie semantiche, `implement_from_plan` se è solo struttura.

## Script

| Comando | Cosa fa | Codici |
|---|---|---|
| `module-order.py --path CARTELLA` | livelli di porting dal grafo degli import; i cicli come gruppo unico | `IMPORT_CYCLE`, `DEPENDENCY_OUTSIDE` (avvisi: non cambiano l'esito); `DEPENDENCY_LOCAL_NAME` (nota); `PARSER_MISSING`, `IMPORTS_NOT_CHECKED`, `FILE_SKIPPED`, `SYMLINK_SKIPPED`, `NO_FILES` (avvisi, `not_run`; non `FILE_SKIPPED` di file di costruzione e modelli); `INDEX_STALE` (`not_run`); `INPUT_NOT_FOUND`, `INPUT_OUTSIDE_ROOT`, `INPUT_UNREADABLE` (`fail`) |

`pass` vuol dire "tutti i file letti e tutti gli import interni risolti", non "ordine giusto": le dipendenze senza import restano da cercare. Se lo script manca o dà `not_run`, dichiaralo nel piano.
