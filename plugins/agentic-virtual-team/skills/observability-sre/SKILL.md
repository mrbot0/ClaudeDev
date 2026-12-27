---
name: observability-sre
description: Observability and reliability method for the Agentic Virtual Team - essential signals, SLOs derived from non-functional requirements, error budgets, symptom-based alerts with runbooks, structured logs without personal data, staging-only load and resilience tests, and verified backup restore drills.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# observability-sre

## Quando usare questa skill

Quando prepari l'osservabilità di un servizio, ne provi l'affidabilità o lo controlli dopo un rilascio. La precarica `ObservabilitySRE`.

## Segnali essenziali

Per ogni servizio che risponde a richieste: latenza, traffico, errori, saturazione. Per code e lavori periodici: età del messaggio più vecchio e ora dell'ultima esecuzione riuscita.

- La latenza si guarda per percentili, separando le richieste fallite: un errore veloce abbassa la media.
- Non sommare e non fare la media dei percentili di più istanze: si aggregano gli istogrammi.
- Etichette a valori limitati. Un ID utente o un URL con parametri come etichetta moltiplica le serie e i costi.
- Le tracce si collegano ai log con l'ID della traccia. Campiona tutte le richieste fallite e una quota delle altre.

## SLO dagli NFR

Uno SLO misura ciò che l'utente nota e viene da un requisito approvato. Se il requisito non dà un numero, chiedilo.

```yaml
slos:
  - {name: api-ordini-disponibilita, requirement: NFR-0003, objective: 99.9, window_days: 30}
  - {name: api-ordini-veloci, requirement: NFR-0004, objective: 95, window_days: 30}
```

- Da 1 a 3 SLO per servizio principale. Un'area di amministrazione usata da tre persone non ne ha bisogno.
- La latenza diventa una quota: «95% sotto 300 ms» è obiettivo 95, con `bad` = richieste oltre 300 ms.
- L'obiettivo non può superare quello delle dipendenze indispensabili: con un database al 99,9% un 99,99% è una promessa vuota.
- `objective` è una percentuale: `99.9`, non `0.999`.

## Budget di errore

```
python "${CLAUDE_PLUGIN_ROOT}/skills/observability-sre/scripts/slo-calc.py" --root "${CLAUDE_PROJECT_DIR}" --slo ops/slo.yaml --metrics misure.json
```

Le misure si esportano dallo strumento di osservabilità, "tramite il manager" e in sola lettura:

```json
{"window": {"start": "2026-09-17T00:00:00Z", "end": "2026-10-17T00:00:00Z"},
 "measurements": {"api-ordini-disponibilita": {"total": 1000000, "bad": 300}}}
```

| Budget usato | Che cosa proponi |
|---|---|
| sotto il 50% | rilasci normali |
| 50-99% | rilasci più piccoli; si cerca che cosa lo consuma |
| 100% o più (`ERROR_BUDGET_EXHAUSTED`) | stop alle funzioni nuove, precedenza all'affidabilità; decide l'utente |

- Il periodo misurato deve coincidere con `window_days` (5% di tolleranza) e finire da non più di due giorni. Altrimenti `not_run`.
- Una chiave ripetuta in misure, SLO o soglie si rifiuta: varrebbe solo l'ultima.
- Una misura assente non è zero errori: spesso è il servizio, o la raccolta, che è fermo.
- Con poco traffico il budget vale meno di un errore (`NOT_ENOUGH_DATA`): allunga la finestra o usa controlli sintetici.

## Allarmi

Un allarme sveglia una persona: deve esserci qualcosa da fare adesso.

| Sbagliato | Giusto |
|---|---|
| CPU oltre l'80% | errori oltre la soglia che consuma il budget del mese in due giorni |
| un pod riavviato | nessuna istanza pronta da 5 minuti |
| disco all'85% | disco pieno entro 4 ore al ritmo attuale |

- Sintomi per chi è di turno; le cause vanno nei cruscotti.
- Consumo del budget su due finestre: 14,4 volte il ritmo su 1 ora e 5 minuti → chiamata; 6 volte su 6 ore e 30 minuti → chiamata; 1 volta su 3 giorni → segnalazione. Valori per uno SLO a 30 giorni.
- Ogni allarme ha `runbook_url`: come confermare, come contenere, a chi passare. Un runbook che dice "indaga" non conta.
- Controlla anche l'assenza di dati (`absent()`): se la raccolta si ferma gli altri allarmi tacciono.

```
python "${CLAUDE_PLUGIN_ROOT}/skills/observability-sre/scripts/alert-rules.py" --root "${CLAUDE_PROJECT_DIR}" --rules ops/allarmi
```

Un runbook nel progetto si controlla; se è vuoto vale come assente. Uno esterno dà `RUNBOOK_NOT_VERIFIED`, che non blocca: aprilo tu. In una cartella si leggono `.yml`, `.yaml` e `.rules`. Un altro file è `FILE_SKIPPED`, con esito `not_run`, solo se è illeggibile o ha una riga che comincia con `groups:`; gli altri, e i file di test di promtool, sono elencati in `ignored`. I file `PrometheusRule` di Kubernetes non si leggono: estrai `spec` in un file.

## Log senza dati personali

- Un oggetto JSON per riga: ora con fuso, livello, servizio, versione, ID della traccia, evento, durata.
- Mai: nomi, email, indirizzi IP completi, corpi delle richieste, token, cookie, query con valori. Un ID interno basta per ritrovare la persona dove serve.
- I dati si tolgono dove il log nasce. Un filtro nella raccolta è una seconda difesa: il testo è già passato in chiaro.
- Conservazione dichiarata e breve; i log di accesso ai dati hanno la loro.

## Test di carico

```
python "${CLAUDE_PLUGIN_ROOT}/skills/observability-sre/scripts/load-test.py" --root "${CLAUDE_PROJECT_DIR}" --script tests/carico/ordini.js --env staging --thresholds tests/carico/soglie.yaml
```

```yaml
thresholds:
  - {requirement: NFR-0004, measure: latency_p95, limit: "300 ms"}
  - {requirement: NFR-0005, measure: error_rate, limit: "1 %"}
```

- `measure`: `latency_avg`, `latency_p50`, `latency_p95`, `latency_p99` (`ms`, `s`), `error_rate` (`%`), `throughput` (`req/s`, `richieste/s`).
- La `Misura` del requisito si legge in tre parti: **che cosa** si misura (testo libero), **un** limite con verso, numero e unità, il **carico** in utenti. Altrimenti è `NFR_NOT_COMPARABLE`, prima di avviare k6, e il messaggio cita la parte non capita. Due esempi:
  - «95° percentile ≤ 300 ms con 50 utenti contemporanei» → `latency_p95`, `300 ms`; il test deve arrivare a 50 utenti;
  - «richieste fallite ≤ 1 %» → `error_rate`, `1 %`.
- Dopo il limite si accetta solo il carico («con 50 utenti», anche `contemporanei`, `simultanei`, `attivi`); dopo una percentuale anche «di richieste fallite» o «di errori». «per mezz'ora», «nel mese», «e nessun errore» vanno in un altro requisito.
- Prima del limite non devono restare numeri, quantità o carichi, neppure a parole. Il testo libero torna in `not_interpreted`, accanto alla Misura intera, anche con `pass`: leggilo, può restringere il requisito («per l'elenco ordini») a qualcosa che lo script di k6 non prova.
- Tutto sta sulla riga della `Misura`: un sottoelenco, un campo ripetuto o una riga del requisito fuori dai campi sono `NFR_NOT_COMPARABLE`. I campi che il modello non prevede (`**Condizioni:**`) finiscono in `not_interpreted`: il confronto non ne tiene conto, leggili.
- Versi: `≤`, «massimo», «al massimo», «non oltre», «non superiore a», «entro»; `<`, «sotto», «meno di», «inferiore a» (l'uguale non basta); `≥`, «almeno», «non meno di» solo per `throughput`. «Il 95% delle richieste entro 300 ms» vale come 95° percentile.
- Non si confrontano: due limiti o due percentili nella stessa Misura, `10 000` o `10.000`, carichi in richieste al secondo o al minuto, sessioni, connessioni, VU, quote di richieste *riuscite*. `latency_avg` vale solo con «tempo medio di risposta» subito prima del limite.
- `limit` ha lo stesso numero e la stessa unità della Misura. Per una Misura non leggibile o una soglia sbagliata si cambia il requisito, con l'utente: due limiti diventano due requisiti.
- Metti sempre una soglia sugli errori: senza, oltre l'1% di richieste fallite le altre misure non valgono.
- Lo script legge `__ENV.AVT_TARGET_URL` e non scrive altri indirizzi, neppure per importare librerie: copiale nel progetto. Se nomina `hosts`, `redirects`, `maxRedirects` o `K6_*`, anche in un commento, è `TARGET_NOT_ALLOWED`: possono portare il carico altrove. Il controllo legge solo il testo di quel file: un nome costruito a pezzi (`'ho' + 'sts'`) e i file importati gli sfuggono, quindi leggili tu.
- Le variabili `HTTP_PROXY`, `HTTPS_PROXY` e `ALL_PROXY` si tolgono: dietro un proxy k6 non controlla più gli indirizzi vietati. Uno staging raggiungibile solo dal proxy non si può provare: le richieste falliscono.
- Si vieta anche ogni sottodominio della produzione, salvo che lo staging sia uno di questi: in quel caso solo l'host esatto.
- Dati e dimensioni dello staging diversi dalla produzione cambiano il risultato: dichiarali accanto ai numeri.

Per capire: carico costante per l'NFR, a gradini per trovare il limite, lungo (ore) per le perdite di memoria. Solo il primo decide il rilascio.

## Resilienza, solo in staging

Un esperimento alla volta: ipotesi («senza la cache la pagina risponde entro 1 s»), guasto, durata, condizione di arresto, come si torna indietro. Comincia da: dipendenza lenta, dipendenza ferma, istanza spenta durante il carico. Una dipendenza lenta fa più danni di una ferma. Nessuno script lo fa: descrivi i passi nel report.

## Backup e ripristino

Un backup mai ripristinato non è un backup. In `project.yaml`:

```yaml
checks:
  restore:
    command: [bash, ops/ripristina.sh, "{backup}"]
    verify: [bash, ops/controlla-dati.sh]
```

```
python "${CLAUDE_PLUGIN_ROOT}/skills/observability-sre/scripts/restore-drill.py" --root "${CLAUDE_PROJECT_DIR}" --backup notte-2026-10-16 --env staging --version 1.4.0
```

- `verify` controlla i dati, non il processo: numero di righe per tabella, data dell'ultimo record, una lettura con l'applicazione. Sbagliato: `pg_isready`. Deve uscire con un codice diverso da 0 se i dati mancano.
- La durata in `steps` si confronta con il tempo di ripristino richiesto (RTO); l'età dell'ultimo record con la perdita ammessa (RPO).
- La prova **sovrascrive i dati dello staging**: avvisa chi lo usa. Un backup di produzione contiene dati personali: si ripristina solo se lo staging ha le stesse protezioni, oppure si anonimizza.
- I comandi leggono `AVT_TARGET`, `AVT_TARGET_URL` e `AVT_BACKUP`. Lo script cerca l'host della produzione negli argomenti, nei file del progetto che nominano e nelle variabili d'ambiente (`PGHOST`, `DATABASE_URL`; non `PATH` né `NO_PROXY`): se c'è, anche in un commento, è `PRODUCTION_TARGET`. Non vede i file citati da altri file, la configurazione fuori dal progetto (`~/.pgpass`) né un database di produzione con un host diverso da quello di `environments`: verificali tu.
- Con `--version` si registra `restore-drill`, che il piano di rollback pretende per le migrazioni irreversibili.

## Dopo un rilascio

Stessi segnali, stesse finestre, prima e dopo: errori, latenza p95, saturazione, code. Guarda almeno un ciclo di traffico normale. Se peggiorano proponi il rollback subito e cerca la causa dopo.

## Script

| Comando | Cosa fa | Codici |
|---|---|---|
| `slo-calc.py --slo F --metrics M` | budget di errore per SLO | `ERROR_BUDGET_EXHAUSTED`, `INPUT_INVALID` (`fail`); `NOT_ENOUGH_DATA`, `METRICS_INVALID`, `WINDOWS_NOT_COMPARABLE`, `RESULT_STALE` (`not_run`) |
| `alert-rules.py --rules F` | file o cartella: runbook di ogni allarme, poi `promtool check rules` | `RULE_INVALID`, `RUNBOOK_MISSING` (`fail`); `NO_RULES`, `FORMAT_UNSUPPORTED`, `FILE_SKIPPED`, `WALK_TRUNCATED`, `TOOL_NOT_INSTALLED` (`not_run`); `RUNBOOK_NOT_VERIFIED` (avviso) |
| `load-test.py --script S --env staging --thresholds F` | k6 in staging e confronto con gli NFR | `NFR_NOT_MET`, `REQ_NOT_FOUND`, `PRODUCTION_TARGET`, `TARGET_NOT_ALLOWED` (`fail`); `NFR_NOT_COMPARABLE`, `NOT_ENOUGH_DATA`, `TOOL_NOT_INSTALLED` (`not_run`); `TOOL_ERROR`, `TOOL_TIMEOUT` (`error`) |
| `restore-drill.py --backup B --env staging [--version V]` | ripristino e controllo dichiarati | `RESTORE_FAILED`, `PRODUCTION_TARGET`, `TARGET_NOT_ALLOWED` (`fail`); `NO_CHECKS_CONFIGURED`, `TOOL_NOT_INSTALLED` (`not_run`); `CONFIG_INVALID`, `TOOL_ERROR`, `TOOL_TIMEOUT` (`error`) |

- `--env` è il nome `staging` di `environments`, mai un indirizzo. Uno staging sulla macchina della produzione, anche su un'altra porta, è `PRODUCTION_TARGET`. Un ambiente dal nome ambiguo (`www`, `demo`) vale come produzione, salvo che l'utente lo elenchi in `release: {non_production: [demo]}`: non aggiungerlo tu. Il DNS non si interroga: se due nomi portano alla stessa macchina lo devi sapere tu.
- `load-test.py` chiede anche che lo staging sia in `dast_allowlist`.
- Tempi massimi: 30 minuti per il carico, un'ora per ciascun comando di ripristino. Avviali in background.
- k6 e promtool non sono stati provati dal vivo con questi script: se l'uscita non si riconosce l'esito non è un successo, riportala. Non confermato: l'uscita di promtool per regole non valide. Nel codice sorgente è 1 per un errore e 3 per un avviso di stile reso bloccante; qui ogni uscita diversa da 0 è `RULE_INVALID`.

Un `not_run` o un `error` non è un successo: dichiaralo nel report.
