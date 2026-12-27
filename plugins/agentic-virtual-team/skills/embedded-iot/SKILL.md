---
name: embedded-iot
description: Firmware and device method for Agentic Virtual Team - memory budget per region read from the linker map, stack, power and real-time limits, MQTT, BLE and Modbus pitfalls, signed over-the-air updates that go back to the previous version, cross-compilation and static analysis.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# embedded-iot

## Quando usare questa skill

Quando il lavoro riguarda firmware, microcontrollori, sensori o aggiornamenti via rete di dispositivi. La precarica `EmbeddedIoT`. Il flusso del task è in `dev-tracking`; qui ci sono decisioni, soglie e controlli propri dei dispositivi.

Un'app che parla con un dispositivo già fatto non è un caso di questa skill: basta `integration-engineering`.

## 1. Vincoli prima del codice

Scrivi questi numeri nel documento delle scelte, ognuno con la fonte (foglio dati, requisito, misura). Un numero senza fonte è una domanda, non una stima.

| Vincolo | Che cosa fissare |
|---|---|
| Memoria | byte di ogni regione, limite per il firmware, spazio per la seconda immagine dell'aggiornamento |
| Energia | capacità della batteria, durata richiesta, corrente in ogni stato e tempo passato in ognuno |
| Tempo | per ogni scadenza: periodo, tempo massimo ammesso, che cosa succede se si manca |
| Vita del dispositivo | cicli di scrittura della flash, anni di aggiornamenti, chi può raggiungerlo fisicamente |

La corrente media è la somma di corrente per frazione di tempo di ogni stato. Quasi sempre decide il tempo passato con la radio accesa, non il processore.

## 2. Memoria

`mem-budget.py` legge la mappa di GNU ld e somma i byte di ogni regione di `MEMORY`. `.data` conta due volte, in RAM e in FLASH, perché i valori iniziali si copiano all'avvio.

- Chiedi la mappa al linker con `-Wl,-Map=build/app.map` e con `LC_ALL=C`: in un'altra lingua le intestazioni cambiano e la mappa non si riconosce.
- Il limite utile è più basso della regione: lascia spazio alla crescita. Senza un requisito proponi il 90% e scrivilo come scelta da confermare.
- Con due copie del firmware il limite è quello di **uno** slot, non della flash intera.
- Lo stack non compare nella mappa se lo script del linker non lo riserva. Misuralo e passalo con `--reserve` su una regione di RAM; altrimenti il risultato porta `STACK_NOT_COUNTED` e la RAM è verificata solo in parte.
- La mappa non dice se una sezione è `(NOLOAD)`. Un buffer con `AT> FLASH` (l'esempio ST per H743 con LwIP) sembra occupare anche la flash: i suoi byte si contano con l'avviso `LOAD_UNCERTAIN`, e se il limite si supera solo per quelli l'esito è `BUDGET_UNCERTAIN` (`not_run`), non un errore. Guarda lo script del linker: se la sezione è davvero `(NOLOAD)`, scrivi `AT>` con la sua stessa regione di RAM; se non è `(NOLOAD)`, `BUDGET_UNCERTAIN` vale come `MEMORY_OVER_BUDGET`.
- Un'area `(NOLOAD)` a indirizzo 0 (ITCMRAM di STM32H7) si confonde con le sezioni di debug, che stanno a 0 anche loro: `SECTION_NOT_PLACED`, anche se la regione manca in `MEMORY`. Dichiara la regione e metti la sezione prima delle altre nello script del linker.
- Per lo stack: `-fstack-usage` di GCC dà i byte di ogni funzione; somma il percorso di chiamata più lungo e il caso peggiore degli interrupt annidati, poi confronta con il livello massimo misurato riempiendo lo stack di un valore noto.
- Heap: evita `malloc` dopo l'avvio in un programma che gira per mesi. La frammentazione non si vede nelle prove brevi.

Sbagliato: "RAM al 70%, siamo larghi", con lo stack non contato.

Giusto: `--reserve RAM=0x800`, dove 0x800 è il massimo misurato più un margine scritto nel report.

**Non segnalare:** una regione piena al 100% perché lo script del linker la riserva apposta (una partizione, un'area di calibrazione); i vuoti di allineamento di pochi byte; `.debug_*` e `.comment`, che non finiscono sul dispositivo.

## 3. Tempo reale

- In un interrupt: leggere il registro, salvare il dato, segnalare. Niente attese, allocazioni, stampe o accessi alla flash.
- Un dato condiviso con un interrupt vuole un accesso atomico o una sezione critica breve. `volatile` da solo non basta per un valore più largo della parola del processore, né per leggi-modifica-scrivi.
- Mutex con ereditarietà di priorità tra attività di priorità diversa; dentro un interrupt mai un mutex.
- Il watchdog lo alimenta un'attività che verifica le altre, non un timer: un timer continua anche con il programma bloccato.
- Ogni attesa su una periferica ha un tempo massimo. Un sensore scollegato non deve fermare il firmware.
- I contatori di tempo tornano a zero: confronta le differenze senza segno, `(uint32_t)(ora - inizio) >= durata`, mai `ora >= inizio + durata`.
- Si misura il caso peggiore sul dispositivo (contatore di cicli o piedino e oscilloscopio). Una media o una prova su PC non dimostra una scadenza.

## 4. Protocolli

**MQTT** (OASIS MQTT 5.0, letto il 2026-12-27)
- QoS 1 consegna almeno una volta: il doppione è normale. Ogni comando porta un identificativo e si esegue una volta sola.
- Un comando non si pubblica come messaggio conservato (`retain`): il dispositivo lo rieseguirebbe a ogni nuova iscrizione. Conservato è lo stato, non l'ordine.
- Il server chiude la connessione dopo una volta e mezza il Keep Alive senza pacchetti: sceglilo con il consumo e con il tempo entro cui serve sapere che il dispositivo è spento (messaggio Will).
- Credenziali diverse per ogni dispositivo e permessi solo sui suoi argomenti. Una password unica nel firmware si estrae da un esemplare e apre tutti.
- TLS con verifica del certificato del server. Serve l'ora giusta: decidi che cosa fare prima che l'orologio sia impostato.

**BLE**
- L'abbinamento "Just Works" cifra ma non autentica: non basta per un comando che apre, avvia o configura.
- Un annuncio si legge da chiunque: niente identificativi personali né misure sensibili.
- La dimensione utile dei pacchetti si negozia: il codice funziona anche con la minima (20 byte per notifica).

**Modbus**
- Non ha autenticazione né cifratura. Il confine è la rete: segmento separato, un solo gateway che scrive, nessuna porta aperta verso internet.
- Il registro "40001" dei manuali è di solito l'indirizzo 0 nel messaggio, e l'ordine delle due parole di un valore a 32 bit cambia da un produttore all'altro. Provali con un valore noto prima di scrivere.
- Una scrittura si rilegge: la risposta dice che il comando è arrivato, non che la macchina l'ha eseguito.

Ciò che arriva da rete, radio o seriale è un dato non fidato: controlla la lunghezza **prima** di copiare, e prova ogni lettore di pacchetti con ingressi troncati e casuali.

## 5. Aggiornamenti via rete

Regola: nessun aggiornamento non firmato, e nessun aggiornamento che può lasciare il dispositivo senza un firmware avviabile.

1. L'immagine è firmata in CI; la chiave privata non sta nel repository né sul dispositivo. Il bootloader verifica la firma **a ogni avvio**, non solo dopo lo scaricamento: un controllo di integrità (CRC, hash) non è una firma.
2. L'immagine porta modello e revisione hardware, e il dispositivo rifiuta quella di un altro.
3. Si scrive nello slot libero. Interruzione di corrente in qualunque punto: riparte la versione vecchia.
4. Il primo avvio è di prova. Il firmware nuovo si conferma solo dopo aver verificato ciò che serve al prossimo aggiornamento: rete, server, periferiche essenziali. Se non si conferma, al riavvio torna la versione precedente. In MCUboot è lo scambio di tipo *test* (docs.mcuboot.com/design.html, letto il 2026-12-27).
5. Le versioni vulnerabili non si reinstallano: contatore di sicurezza in memoria protetta, che avanza **solo dopo la conferma**, altrimenti il ritorno al punto 4 non è più possibile.
6. Rilascio a gruppi, con un criterio scritto per fermarsi.

Sbagliato: confermare l'immagine nella prima riga di `main`. Il ritorno indietro c'è, ma non scatta mai.

Prove da fare e scrivere nel report: immagine senza firma, firma di un'altra chiave, immagine tagliata, corrente tolta durante scrittura e scambio, firmware che si blocca all'avvio, versione più vecchia. Senza dispositivo o emulatore sono **non eseguite**: elencale, non darle per superate.

Interfacce di debug (JTAG, SWD, console seriale) chiuse in produzione. Per un dispositivo venduto nell'Unione europea il produttore segnala le vulnerabilità sfruttate entro 24 ore, dall'11 settembre 2026 (Commissione europea, pagina "CRA reporting", letta il 2026-12-27): se riguarda il progetto, indicalo per `ComplianceRegulatory`.

## 6. Compilazione e analisi statica

I linguaggi dei livelli 1 e 2 di `run-checks.py` non comprendono C, C++ e Rust. Cross-compilazione e analisi statica si dichiarano come voci proprie del livello 3 in `project.yaml`:

```yaml
checks:
  level3:
    - {name: firmware, command: [cmake, --build, build/arm]}
    - {name: cppcheck, command: [cppcheck, "--enable=warning,portability", "--error-exitcode=1", "{files}"]}
```

```
python "${CLAUDE_PLUGIN_ROOT}/skills/deterministic-checks/scripts/run-checks.py" --root "${CLAUDE_PROJECT_DIR}" run --level 3 --files src/main.c
```

- La versione del compilatore è fissata nel progetto: un'altra versione cambia dimensioni e tempi.
- `-Wall -Wextra -Werror` sul codice del progetto, non su quello del produttore.
- La logica senza registri si prova sul PC, con le periferiche dietro un'interfaccia. Tempi, consumi e radio no.
- Se lo strumento manca l'esito è `not_run`: scrivi quale build non è stata fatta.

## 7. Comandi

```
python "${CLAUDE_PLUGIN_ROOT}/skills/embedded-iot/scripts/mem-budget.py" --root "${CLAUDE_PROJECT_DIR}" --map build/app.map --limit FLASH=90% --limit RAM=18K --reserve RAM=0x800
```

- `--limit REGIONE=N` in byte, `K`, `M` o `%`; si ripete. Senza, il limite è la dimensione della regione. I nomi sono quelli di `MEMORY` nello script del linker.
- `--reserve REGIONE=BYTE` aggiunge stack e heap misurati, se lo script del linker non li riserva.
- Due regioni con la stessa origine e la stessa lunghezza (flash e PSRAM di ESP32-S3) sono una sola con due nomi (`aliases`). Due indirizzi diversi per la stessa memoria fisica (IRAM e DRAM di ESP32) non si vedono: somma tu.
- I byte usati arrivano fino alla fine dell'ultima sezione, vuoti compresi (`holes`), come `--print-memory-usage` del linker. Una sezione messa apposta in fondo alla flash fa sembrare piena la regione: dalle una regione propria.
- Legge solo mappe di GNU ld. Con LLD, IAR, Keil o una mappa tagliata l'esito è `not_run`: usa il rapporto di quel linker e scrivi che il controllo è manuale.

## Script

| Comando | Cosa fa | Codici |
|---|---|---|
| `mem-budget.py --map F [--limit R=N] [--reserve R=N]` | byte usati di ogni regione contro il limite | `MEMORY_OVER_BUDGET` (`fail`); `MAP_INCOMPLETE`, `SECTION_NOT_PLACED`, `REGION_UNBOUNDED`, `BUDGET_UNCERTAIN`, `FORMAT_UNSUPPORTED` (`not_run`); `STACK_NOT_COUNTED`, `LOAD_UNCERTAIN` (avvisi) |
| `run-checks.py run --level 3 --files ...` | build e analisi statica dichiarate nel progetto | `CHECK_FAILED`, `TOOL_NOT_INSTALLED`, `NO_CHECKS_CONFIGURED` |

`not_run` non è un successo: scrivi nel report quale controllo manca e perché.
