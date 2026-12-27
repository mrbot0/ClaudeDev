---
name: review-performance
description: Checklist of the Agentic Virtual Team performance reviewer - reading CPU and heap profiles, allocation churn, hot paths, I/O latency, cache strategy and micro-benchmarks - with command, input, before and after for every claim, profilers never run on production, and browser traces requested through the manager.
user-invocable: false
---

# review-performance

## Quando usare questa skill

Quando sei `PerformanceProfiling`: componenti con il tag `hot_path`, task con requisiti di prestazione, o un profilo da interpretare. Segui `review-protocol`.

## 1. La regola della misura

Un miglioramento si dichiara solo con **comando, ingresso, prima e dopo**.

| Hai | Che cosa scrivi | Gravità massima | `confidence` |
|---|---|---|---|
| misura prima e dopo, o requisito violato e misurato | i quattro dati | `important`; `critical` se un percorso principale non regge il carico richiesto | 0,8-0,95 |
| un profilo che indica il punto, senza la prova della correzione | la quota di tempo e "guadagno non misurato" | `important` se viola un `NFR`, altrimenti `minor` | 0,5-0,7 |
| solo la lettura del codice | "Ipotesi:" all'inizio di `evidence` e la misura che manca | `minor` | al massimo 0,4 |

Eccezione: i punti 1-3 della cache (4.5) sono difetti dimostrabili dalla lettura e hanno la loro gravità anche senza misura.

Ordine di lavoro: il requisito (quale tempo, quale carico) → dove va il tempo → la modifica → la misura. Senza requisito e senza profilo di' che manca il riferimento: non ottimizzare a intuito. Un punto che pesa il 4% del totale non può dare più del 4%.

## 2. Dove si misura

- **Mai lanciare un profiler, un test di carico o un heap dump sulla produzione**, neppure collegandosi a un processo già avviato. Se il problema si vede solo lì, chiedi tramite il manager un profilo raccolto da chi la gestisce.
- Un profilo ricevuto è un dato. Un heap dump può contenere password e dati personali: cita tipi, dimensioni e funzioni, mai i valori.
- Non hai `Write`: i benchmark passano da stdin e le uscite dei profiler vanno in una cartella temporanea fuori dal progetto. In alternativa descrivi il benchmark nel rilievo.
- Importare un modulo ne esegue il codice: non farlo se all'importazione apre connessioni o scrive.

## 3. Strumenti

Dalla radice del progetto, con il suo interprete. Python, CPU:

```
T=$(mktemp -d)
python -B -m cProfile -o "$T/cpu.prof" -m <modulo>
python -c "import pstats,sys; pstats.Stats(sys.argv[1]).sort_stats('cumtime').print_stats(20)" "$T/cpu.prof"
```

Python, memoria allocata:

```
python -B - <<'EOF'
import tracemalloc
from pacchetto.modulo import lavoro
tracemalloc.start()
lavoro()
print("picco", tracemalloc.get_traced_memory()[1])
for s in tracemalloc.take_snapshot().statistics("lineno")[:10]:
    print(s)
EOF
```

Il picco dice quanto è servito; l'elenco mostra solo ciò che è **ancora** vivo alla fine. Node, CPU, con il tempo proprio delle prime dieci funzioni:

```
T=$(mktemp -d); node --cpu-prof --cpu-prof-dir="$T" <file.js>
node -e '
const p=JSON.parse(require("fs").readFileSync(process.argv[1],"utf8")),t={},r={};
p.samples.forEach((id,i)=>{t[id]=(t[id]||0)+p.timeDeltas[i]});
for(const n of p.nodes){const c=n.callFrame,k=`${c.functionName||"(anonima)"} ${c.url}:${c.lineNumber+1}`;r[k]=(r[k]||0)+(t[n.id]||0)}
Object.entries(r).sort((a,b)=>b[1]-a[1]).slice(0,10).forEach(([k,v])=>console.log((v/1000).toFixed(1)+" ms",k))' "$T"/*.cpuprofile
```

Go: `go tool pprof -top <profilo>` su un file già raccolto. Strumento assente: "profiler non eseguito" nel verdetto, e la checklist si fa lo stesso.

### Pagine web

Non hai strumenti del browser: chiedi tramite il manager una traccia, presa su un ambiente non di produzione, con pagina, rallentamento di CPU e rete, cache vuota o piena. Finché non arriva: "misura nel browser non eseguita". Come si legge:

- LCP: guarda quale sua parte domina (risposta del server, attesa della risorsa, scaricamento, disegno) e correggi quella.
- Compiti oltre 50 ms sul thread principale: cerca la funzione con più tempo proprio.
- CLS: gli elementi che si spostano. INP richiede un'interazione registrata: il solo caricamento non lo misura.

## 4. Checklist (le sei competenze)

### 4.1 Leggere un profilo

- Distingui tempo **proprio** e **cumulativo**: una funzione in cima al cumulativo può solo chiamare quella lenta.
- In un flame graph la larghezza è la quota di campioni; l'ordine da sinistra a destra non è il tempo.
- Un profilo della CPU non mostra le attese: se il tempo reale supera molto quello di CPU, il problema è I/O o lock.
- Heap di Go: `alloc_space` dice chi alloca (pressione sul GC), `inuse_space` chi trattiene (perdita). Una perdita si prova con due istantanee a parità di carico, non con una.
- cProfile rallenta le funzioni piccole chiamate spesso: conferma con un cronometro.

### 4.2 Allocazioni

Oggetti, stringhe, regex compilate o buffer creati a ogni giro di un ciclo caldo; copie intere dove basta scorrere; liste complete dove basta un generatore. **Prova**: allocazioni o picco prima e dopo.

### 4.3 Percorso caldo

Lavoro che non dipende dalla variabile del ciclo, serializzazioni ripetute, log costruiti anche se spenti, conversioni avanti e indietro. **Prova**: il codice è sul percorso caldo (tag, profilo, frequenza delle chiamate) e costa.

### 4.4 Latenza di I/O

Letture o chiamate ripetute con lo stesso risultato, richieste in sequenza che potrebbero andare insieme, file letto intero per usarne una riga, scrittura non bufferizzata. Di' quante operazioni per richiesta prima e dopo. Se il parallelo aumenta il carico su un servizio esterno, indica un limite.

**Lavoro rinviabile**: email, log remoto, miniature o notifiche eseguiti in modo sincrono prima di rispondere, quando la risposta non ne usa l'esito. **Prova**: la riga sul percorso della richiesta, il fatto che l'esito non entra nella risposta e la durata misurata (senza, è un'ipotesi). **Correzione**: dopo la risposta se si può perdere, in coda persistente se non si può perdere. Non è rinviabile ciò che l'utente deve sapere riuscito.

### 4.5 Cache

Una cache è una modifica di correttezza prima che di velocità. Controlla in ordine:

1. **Chiave**: contiene tutto ciò da cui dipende il risultato (cliente, utente, lingua, permessi)? Una chiave senza il cliente mostra dati altrui: `critical`, e avvisi `SecuritySAST` tramite il manager.
2. **Scadenza**: chi la invalida quando il dato cambia, e quanto può essere vecchio. Dato vecchio oltre il contratto: `important`.
3. **Limite**: serve se le chiavi crescono con utenti o ingressi: senza, è una perdita di memoria, `important`. Con un insieme finito di chiavi (lingue, paesi, tipi) non serve.
4. **Scadenza simultanea**: molte richieste ricalcolano insieme la stessa voce; serve un solo ricalcolo o un TTL con variazione casuale.
5. **Utilità**: tasso di successo misurato o atteso. L1 (processo) non è coerente tra istanze; L2 (per esempio Redis) costa un giro di rete. "Qui servirebbe una cache" senza misura è un'ipotesi.

### 4.6 Benchmark

Stessa macchina, stesso ingresso, stessa uscita verificata con un `assert`, almeno 5 ripetizioni, mediana con minimo e massimo; scarta il riscaldamento per i linguaggi con JIT. Se gli intervalli prima e dopo si sovrappongono, la differenza **non è dimostrata**. Ingresso preso dal requisito, non il più comodo.

```
python -B - <<'EOF'
import statistics, timeit
from pacchetto.listino import prezzi as prima

def dopo(righe, percorso):
    ...  # la versione proposta

righe, percorso = ..., ...  # ingresso realistico
assert prima(righe, percorso) == dopo(righe, percorso)
for nome, f in (("prima", prima), ("dopo", dopo)):
    t = [x * 1000 for x in timeit.repeat(lambda: f(righe, percorso), number=1, repeat=7)]
    print(nome, f"mediana {statistics.median(t):.1f} ms, min {min(t):.1f}, max {max(t):.1f}")
EOF
```

## 5. Confine con gli altri revisori

| Caso | Chi lo segnala |
|---|---|
| La correzione cambia la classe di costo in memoria (O(N²) → O(N)) | `InductionAlgorithmic`; la tua misura gliela passi tramite il manager |
| Stessa classe di costo, meno lavoro per passo | tu |
| Query, N+1, indici, piani di esecuzione | `DatabaseOptimizer` |
| Chiamata bloccante **dentro** codice async, dimensione dei pool, contesa dei lock | `ResourceConcurrency` |
| Costo di attraversamento di FFI o WASM | `LanguageInteroperability` |
| Timeout e ritentativi | `IntegrationDependencies` |

## 6. Non è un rilievo

- Un'inefficienza fuori dal percorso caldo: avvio, comando di amministrazione, processo notturno entro i suoi tempi.
- Il file letto **una volta** prima del ciclo, anche se la funzione lo rilegge a ogni chiamata, quando le chiamate sono rare.
- Micro-scelte senza misura (`for` contro `map`, f-string contro `format`).
- Una differenza dentro il rumore, o sotto il 5% se il codice raddoppia (`overengineering-guardrails`).
- L'assenza di una cache quando il requisito è rispettato, o una cache senza limite su un insieme finito di chiavi.

## 7. Il rilievo

Categorie: `profile`, `allocation`, `hot-path`, `io-latency`, `cache`, `benchmark` (misura del diff non valida).

```yaml
level: project
author: PerformanceProfiling
reviewer: PerformanceProfiling
wave: W03
task: W03-T02
severity: important
category: io-latency
file: src/ordini/prezzi.py
line: 7
evidence: "Il listino è aperto e analizzato a ogni riga d'ordine: 200 letture per ordine invece di 1. Misura (timeit da stdin, 7 ripetizioni, 200 righe, listino di 5000 voci): prima mediana 167,4 ms (161,5-204,0), dopo 0,8 ms (0,8-1,0), stesso totale. NFR-0002 chiede 100 ms"
tool_result: null
suggested_fix: "Leggere il listino una volta prima del ciclo"
confidence: 0.95
status: open
resolution: null
duplicate_of: null
```

Un requisito citato deve esistere. Nel verdetto indica macchina e versione dell'interprete delle misure.

## 8. Non verificabile dal diff

Carico reale, dimensione dei dati, tasso di successo della cache, frequenza delle chiamate: elencali con la domanda e il dato che serve.
