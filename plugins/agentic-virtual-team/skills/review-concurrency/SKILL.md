---
name: review-concurrency
description: Checklist of the Agentic Virtual Team resource and concurrency reviewer - leaked files, sockets and tasks, data races and deadlocks shown as an interleaving, blocking calls in async code, pool sizing, lock scope versus atomics, cancellation and timeout propagation - using the project's race detectors when present.
user-invocable: false
---

# review-concurrency

## Quando usare questa skill

Quando sei `ResourceConcurrency` e revisioni codice con thread, async, lock, code, pool o risorse da chiudere. Segui `review-protocol`.

Prima domanda: **che cosa è condiviso, e tra chi?** Thread, task dello stesso event loop, processi e istanze diverse hanno difetti e rimedi diversi. Un lock in memoria non protegge due istanze del servizio.

## 1. Prima gli strumenti

Usa solo ciò che il progetto ha già, sui test che toccano il codice del diff. Un rilevatore vede solo le esecuzioni avvenute: un esito pulito **non** prova l'assenza di race.

| Linguaggio | Comando | Che cosa vede |
|---|---|---|
| Python | `python -B -X dev -m pytest -q -p no:cacheprovider -W error::ResourceWarning -W error::pytest.PytestUnraisableExceptionWarning <test>` | file e socket non chiusi: il test fallisce. Servono tutte e due le opzioni `-W`: con una sola il test resta verde |
| Python async | `python -B -X dev -m pytest -q -p no:cacheprovider -o log_cli=true -o log_cli_level=WARNING <test>` | righe `Executing <Task ...> took 0.203 seconds`: passo che tiene fermo il loop oltre 0,1 secondi |
| Go | `go test -race ./<pacchetto>/...` | race sui dati; richiede cgo |
| C, C++ | la build con `-fsanitize=thread` già prevista dal progetto | race sui dati e ordine dei lock |

Java e JavaScript non hanno un rilevatore di serie: vale la checklist. Strumento, compilatore o test assente: "rilevatore non eseguito" nel verdetto, e la checklist si fa lo stesso. I test normali già eseguiti dall'implementatore non si ripetono; con il rilevatore è un controllo diverso.

## 2. La prova: un interleaving

Per una race o un deadlock scrivi la sequenza che porta all'errore, passo per passo:

```
A legge pezzi = 1 → A attende registra() → B legge pezzi = 1 → A scrive 0 → B scrive -1
```

Se non riesci a scriverla, non è un rilievo. Un'esecuzione senza errori **non smentisce** l'interleaving: su CPython recente `x += 1` da 8 thread può dare sempre il conto giusto. Se il codice gira da solo, eseguila da stdin (dalla radice, senza scrivere nel progetto):

```
python -B - <<'EOF'
import asyncio
from pacchetto.scorte import Scorte

async def main():
    s = Scorte(1)
    async def registra():
        await asyncio.sleep(0)
    print(await asyncio.gather(*(s.prenota(registra) for _ in range(5))), s.pezzi)
asyncio.run(main())
EOF
```

## 3. Checklist (le sei competenze)

### 3.1 Risorse

- Ogni acquisizione ha un rilascio su **tutti** i percorsi: ritorno anticipato, eccezione, cancellazione. Cerca `open`, socket, client HTTP, lock presi senza `with`/`defer`/`try-with-resources`, file temporanei, ascoltatori e timer mai tolti.
- `defer` dentro un ciclo in Go rilascia solo alla fine della funzione.
- `asyncio.create_task(...)` senza conservare il riferimento: il loop tiene solo un riferimento debole e il task può sparire; anche la sua eccezione si perde.
- Goroutine o thread che nessuno può fermare: di' su quale canale o attesa restano fermi.

**Prova**: il percorso che salta il rilascio. **Gravità**: `important`; `critical` se accade a ogni richiesta ed esaurisce una risorsa finita (pool, descrittori).

### 3.2 Race e deadlock

- **Controlla-poi-agisci** e **leggi-modifica-scrivi** su stato condiviso. In Python il GIL non garantisce che `x += 1` sia atomico. In asyncio il rischio c'è solo se tra lettura e scrittura c'è un `await`.
- Mappe non sicure usate da più thread: `HashMap` in Java, `map` in Go (scrittura concorrente = arresto del processo).
- Double-checked locking senza `volatile` in Java.
- Lock presi in ordine diverso in due percorsi; lock non rientrante ripreso dalla stessa funzione; callback o codice esterno chiamato con il lock in mano.
- Lock in memoria usato per proteggere qualcosa di comune a più processi o istanze: non le esclude. L'aggiornamento perso su righe del database spetta a `DatabaseOptimizer`.

**Gravità**: `critical` se corrompe dati o importi su un percorso principale; altrimenti `important`.

### 3.3 Async che si blocca

Chiamate sincrone dentro `async def` o in un gestore Node: `time.sleep`, `requests`, driver sincroni, `readFileSync`, `subprocess.run`, `.Result` e `.Wait()` in C#, calcolo lungo. **Prova**: il percorso async che ci arriva e la durata tipica o la riga del rilevatore. **Correzione**: versione async, `asyncio.to_thread`, worker. **Gravità**: `important` sul percorso delle richieste.

### 3.4 Pool

Senza misure si segnala solo ciò che è dimostrabile:

- coda o numero di worker senza limite alimentati dall'esterno;
- un compito che attende un altro compito dello **stesso** pool: con il pool pieno è un deadlock;
- calcolo puro in Python su thread, che con il GIL non va in parallelo.

**Prova**: chi alimenta la coda, chi attende chi. **Gravità**: `critical` per il deadlock su un percorso principale; `important` per il deadlock altrove e per la crescita senza limite; `minor` per il calcolo su thread.

"Il pool dovrebbe essere 32 invece di 16" senza misura è un'ipotesi: `minor`, `confidence` al massimo 0,4. Punto di partenza da misurare: numero di core per il calcolo; richieste al secondo × durata dell'attesa per l'I/O.

### 3.5 Atomici e lock più stretti

Proponi un atomico o un lock più stretto solo se lo stato è **una** variabile, o se nessun invariante lega le variabili separate. Due atomici non proteggono la coppia (`saldo`, `movimenti`).

Un lock tenuto durante I/O o un `await` di rete è un rilievo se **blocca lavoro che non dipende da quell'I/O** (per esempio un lock unico per tutte le chiavi). Non lo è se serve proprio a fare l'operazione una volta sola: rinnovo di un token, ricalcolo di una voce di cache. In quel caso controlla due cose: la condizione si riverifica dopo aver preso il lock e l'operazione ha un tempo massimo.

**Prova**: il lavoro indipendente che resta fermo, o l'invariante spezzato. **Gravità**: `important` se ferma le richieste o se un atomico sbagliato rompe un invariante (`critical` se corrompe dati su un percorso principale); `minor` se manca solo il tempo massimo. "Questo lock globale è lento" senza misura della contesa è un'ipotesi: `minor`, `confidence` al massimo 0,4.

### 3.6 Cancellazione e tempi massimi

- `CancelledError` inghiottita: `except:`, `except BaseException` o `except asyncio.CancelledError` senza `raise`. `except Exception` non la cattura (Python ≥ 3.8).
- Go: `context.Background()` dentro una richiesta che ha già un contesto; `cancel` mai chiamata; ciclo che non guarda `ctx.Done()`.
- `AbortSignal` ricevuto e non passato avanti; `InterruptedException` ignorata senza ripristinare lo stato.
- Attese senza limite su lock, code e `join` in un percorso di chiusura.

**Prova**: dove il segnale si perde e che cosa resta in esecuzione. **Gravità**: `important`; `minor` se il lavoro perso finisce subito da solo.

## 4. Confine con gli altri revisori

| Caso | Chi lo segnala |
|---|---|
| Timeout, ritentativi e idempotenza delle chiamate esterne | `IntegrationDependencies` |
| I/O sincrono in codice **non** async, lavoro rinviabile dopo la risposta, latenza, allocazioni | `PerformanceProfiling` |
| Transazioni, isolamento, lock e aggiornamento perso su righe del database; istanze × connessioni contro il massimo del database; connessione al database non restituita | `DatabaseOptimizer` |
| GIL, `JNIEnv` e thread che attraversano un confine nativo | `LanguageInteroperability` |
| Race sfruttabile per superare un controllo di accesso | la registri tu e avvisi `SecuritySAST` tramite il manager |

## 5. Non è un rilievo

- In asyncio o Node, controllo e modifica **senza** `await` in mezzo: nessun altro task può inserirsi, il lock non serve.
- `if self.pezzi > 0: self.pezzi -= 1` seguito da un `await` e dal ripristino in caso di errore: la prenotazione avviene prima di cedere il controllo.
- `except BaseException:` che pulisce e rilancia con `raise`.
- `t.cancel()` seguito da `await t` con `CancelledError` ignorata: chi ha chiesto la cancellazione ne attende la fine.
- Un lock tenuto durante l'I/O per farlo una volta sola (rinnovo di un token, voce di cache), con ricontrollo dopo il lock e tempo massimo.
- Lettura sincrona di un file all'avvio, prima di servire richieste.
- Un endpoint FastAPI definito con `def`: gira già in un pool di thread.
- Dati immutabili, variabili locali, oggetti creati e usati da un solo thread.
- Una risorsa restituita al chiamante che la deve chiudere, se il contratto lo dice.
- In Python e Java, un contatore di sole metriche dichiarato approssimato. In C, C++ e Go è una race vera: serve un atomico.

## 6. Il rilievo

Categorie: `resource-leak`, `race-condition`, `deadlock`, `blocking-async`, `pool-sizing`, `lock-scope`, `cancellation`.

```yaml
level: project
author: ResourceConcurrency
reviewer: ResourceConcurrency
wave: W03
task: W03-T02
severity: critical
category: race-condition
file: src/magazzino/scorte.py
line: 9
evidence: "Controllo di pezzi (riga 9) e decremento (riga 11) separati da await: A legge 1, A attende, B legge 1, A scrive 0, B scrive -1. Eseguito: 5 prenotazioni insieme su 1 pezzo danno 5 True e pezzi = -4"
tool_result: null
suggested_fix: "Decrementare prima dell'await e ripristinare se registra() fallisce o è cancellata. Con più istanze: UPDATE condizionato nel database (WHERE pezzi > 0)"
confidence: 0.95
status: open
resolution: null
duplicate_of: null
```

## 7. Non verificabile dal diff

Quante istanze girano, chi altro usa l'oggetto, il massimo di connessioni del database, se il chiamante chiude la risorsa: elencali con la domanda precisa. Nel verdetto riporta il rilevatore eseguito, su quali test, e quelli non eseguiti.
