---
name: release-gate
description: Release gate of the Agentic Virtual Team - the order of a release, the checklist built on recorded outcomes for one version and its exact artifacts, the exact wording of the production approval request and the release register. Prepares and records, never deploys.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# release-gate

## Quando usare questa skill

Nella fase `rilascio` e nel flusso `release`. La usano `DeliveryLead`, che decide se si può chiedere la produzione, e `DeploymentOrchestrator`, che registra i rilasci. Come si rilascia (canary, controlli, ritorno indietro) è in `deployment-strategy`.

Nessuno script del plugin rilascia. Rilascia la pipeline o il comando dichiarato dal progetto; gli script preparano, controllano e registrano.

## Una versione, gli stessi artefatti

Tutto il gate parla di una versione e dei suoi artefatti. Si costruiscono una volta e si portano gli stessi artefatti da staging alla produzione: ricostruirli per la produzione annulla ogni controllo già fatto.

- L'artefatto è un file del progetto (`dist/app-1.4.0.tar.gz`) oppure un'immagine con la sua impronta (`registro/app@sha256:…`). Un'etichetta come `app:1.4.0` si può riscrivere e viene rifiutata.
- Un artefatto è il suo sha256: conta il contenuto, non il percorso né la data del file. Se cambia un byte, gli esiti di prima non valgono.
- Un rilascio con più artefatti: ripeti `--artifact`, uno per artefatto, in ogni comando di questo gate, in `health-check.py` e in `rollback-plan-check.py`. SBOM, ricerca e firma si eseguono una volta per artefatto. Un manifesto che elenca le immagini non le sostituisce: i controlli vedrebbero solo il manifesto.

## Che cosa dichiara il progetto

In `.team-memory/config/project.yaml`, deciso dall'utente:

```yaml
release:
  platforms: [linux/amd64, linux/arm64]
  signer:
    identity: "https://github.com/acme/app/.github/workflows/release.yml@refs/tags/v{version}"
    issuer: "https://token.actions.githubusercontent.com"
```

- `platforms`: serve solo se si rilascia un'immagine. Il gate vuole `sbom` e `sbom-scan` a `pass` per **ognuna**, con lo stesso nome (`linux/arm64` e `linux/arm64/v8` sono due voci diverse). Se manca è `PLATFORMS_NOT_DECLARED`.
- `signer`: serve sempre. Il gate accetta solo una firma di questa identità e di questo emittente, confrontati per intero con la configurazione di adesso. Se manca è `SIGNER_NOT_DECLARED`. `{version}` diventa la versione che si rilascia ed è il solo segnaposto; a `signature.py` si passa l'identità già completa.
- Non aggiungere né cambiare queste voci tu per aprire il gate: chiedi i valori "tramite il manager".

## Quale ambiente è la produzione

Nel dubbio, lo è. Non è produzione solo un ambiente di `environments` che:

- si chiama `dev`, `development`, `test`, `qa`, `staging`, `stage`, `collaudo`, `preview`, `preprod`, `pre-prod` o `local`, da solo o seguito da altro (`qa-3`, `staging_eu`); `staging-prod` resta produzione;
- oppure è elencato dall'utente in `project.yaml`, sotto `release:`, con `non_production: [demo]`. Non aggiungerlo tu per aprire un gate.

Un ambiente con lo stesso host e porta di una produzione è produzione comunque si chiami. L'ambiente delle prove deve chiamarsi proprio `staging`: solo da lì si registra l'esito `smoke`, e senza un rilascio concluso bene in `staging` la produzione resta chiusa.

## Ordine

1. **Prerequisiti**: accettazione conclusa, nessun rilievo bloccante aperto, pipeline verde. Se ne manca uno, fermati e dillo.
2. **Artefatto**: SBOM, ricerca delle vulnerabilità e verifica della firma (`supply-chain`).
3. **Staging**: `release-record.py start`, rilascio, `finish`.
4. **Prove in staging**: ritorno indietro (esito `rollback`), poi di nuovo la versione nuova, salute (esito `smoke`) e test end-to-end.
5. **Richiesta di approvazione** con la riga esatta (sotto).
6. **Checklist di produzione** con l'`APR`, subito: una richiesta di produzione successiva, respinta o in attesa, annulla questo sì. Solo con `pass` si assegna la produzione.
7. **Produzione**: `start` con l'`APR`, rilascio, `finish`. Poi il controllo dopo il rilascio.

Se `environments` non ha la produzione, il flusso si ferma al punto 4 e lo dichiari: non chiedere un indirizzo per proseguire.

## Checklist

```
python "${CLAUDE_PLUGIN_ROOT}/skills/release-gate/scripts/release-checklist.py" --root "${CLAUDE_PROJECT_DIR}" check --env staging --version 1.4.0 --artifact dist/app-1.4.0.tar.gz
```

```
python "${CLAUDE_PLUGIN_ROOT}/skills/release-gate/scripts/release-checklist.py" --root "${CLAUDE_PROJECT_DIR}" check --env production --version 1.4.0 --artifact dist/app-1.4.0.tar.gz --approval APR-0012
```

È l'**anteprima** di `release-record.py start`, che ripete gli stessi controlli prima di registrare: un `pass` di ieri non apre nulla. Non rifà le prove: legge gli esiti in `stato/rilascio/<nome>/`, uno per artefatto, scritti dagli script che le eseguono.

| Esito | Chi lo scrive | Staging | Produzione | Codice |
|---|---|---|---|---|
| `sbom`, per piattaforma | `sbom.py` | sì | sì | `SBOM_MISSING` |
| `sbom-scan`, per piattaforma | `sbom-scan.py` | sì | sì | `SBOM_SCAN_MISSING`, `SBOM_SCAN_FAILED` |
| `signature` | `signature.py verify` | sì | sì | `SIGNATURE_INVALID` |
| `smoke` | `health-check.py` in staging | no | sì | `SMOKE_FAILED` |
| `rollback` | `rollback-plan-check.py` | no | sì | `ROLLBACK_PLAN_MISSING`, `ROLLBACK_NOT_TESTED` |
| `restore-drill`, solo con una migrazione irreversibile | `restore-drill.py` | no | sì | `BACKUP_NOT_VERIFIED` |
| rilascio in `staging` | `release-record.py` | no | sì | `VERSION_NOT_DEPLOYED` |
| approvazione | la risposta dell'utente | no | sì | `PROD_APPROVAL_MISSING` |

Un esito conta solo se è `pass`, della stessa versione, dello stesso contenuto e scritto dal suo strumento. Vale l'ultimo: un controllo rifatto e non superato, anche solo interrotto, toglie quello buono. In produzione il registro deve dire che questa versione è stata rilasciata bene in `staging` con **gli stessi** artefatti, né uno di più né uno di meno. `smoke` vale solo se è stato eseguito dopo la fine dell'ultimo rilascio riuscito di quella versione in `staging`: dopo ogni nuovo rilascio lì si ripete. `not_run` non è `pass`: una ricerca delle vulnerabilità senza database non dice "nessuna vulnerabilità". Se uno strumento manca il gate resta chiuso, e che cosa fare lo decide l'utente, non tu.

**Non scrivere a mano** un file di `stato/rilascio/`: è la prova di un controllo eseguito. Se manca, esegui il controllo.

**Quando il gate non si può aprire.** Alcuni progetti non arrivano mai a `pass`: immagini con pacchetti `rpm` (Red Hat, Rocky, SUSE) e binari Go, che restano `not_run` nella ricerca delle vulnerabilità, oppure una vulnerabilità da 7.0 in su senza una versione corretta, che resta `fail`. In questi casi il plugin **non rilascia**, e dentro il gate non esiste un'eccezione: nessuna risposta dell'utente cambia un esito. Digli quale controllo lo impedisce e che cosa può cambiare (immagine base, dipendenza). Può sempre rilasciare fuori dal gate, con i suoi strumenti e sotto la propria responsabilità: il team non esegue quel rilascio, non lo scrive nel registro e nel rapporto lo indica come non verificato.

**Che cosa il gate non può sapere.** Esiti e registro sono file del progetto, senza firma: gli script si fidano di ciò che c'è scritto. Lo script non vede che cosa rilascia davvero la pipeline: verifica tu che pubblichi proprio l'impronta registrata.

Il risultato riporta il firmatario atteso (`signer`) e le piattaforme (`platforms`): copiali nel piano di rilascio. La checklist non sa se i test end-to-end sono passati, se i costi sono accettabili o se i rilievi sono chiusi: verificali tu e scrivili nel piano di rilascio.

## La richiesta per la produzione

Il messaggio lo prepara `ProjectReporter` con `user-checkpoint`. Dagli il testo della domanda, con questa riga **da sola**:

```
deploy production: 1.4.0 sha256:<64 cifre esadecimali>
```

**Non comporla a mano**: esegui la checklist di produzione senza `--approval` e copia `approval_line` dal risultato. L'impronta è calcolata sui file veri: il sì vale per quei byte, e se la 1.4.0 si ricostruisce dopo il sì, anche ripassando da staging, ne serve uno nuovo. Con più artefatti l'impronta li riassume tutti, in qualunque ordine li passi. Con più ambienti di produzione la riga dice anche quale (`deploy production: 1.4.0 prod-eu sha256:…`).

- **Una sola** riga di questo tipo per domanda: due rilasci sono due domande.
- Vale un'`action`, oppure l'`approval` della fase `rilascio`, sempre con risposta `approve`. La riga serve in tutti e due i casi: un "sì, rilascia", o una riga senza impronta, non apre la produzione.
- Un sì vale per **un solo avvio**. Un secondo tentativo, anche della stessa versione, vuole un'altra `APR`. L'uso resta scritto nell'`APR` stessa (`used`).
- Vale solo nel flusso in cui è stato dato. Senza un flusso registrato non vale nessun sì (`FLOW_NOT_RECORDED`).
- L'`APR` si usa prima di salvarla in un commit: una voce già in un commit può venire da un altro ramo (`APPROVAL_COMMITTED`).
- Una migrazione dati irreversibile vuole un'`action` a parte (`deployment-strategy`). Checklist e `start` ricontrollano anche quel sì (`MIGRATION_APPROVAL_MISSING`); l'avvio in produzione lo consuma, ripetere i controlli no.

Nel messaggio scrivi ciò che serve per decidere: che cosa cambia per gli utenti, che cosa può andare storto, quanto dura il ritorno indietro, che cosa **non** è stato controllato.

Sbagliato: «Approvi il rilascio? Tutti i controlli sono passati.»

Giusto: «Pubblico la 1.4.0? Aggiunge l'esportazione CSV. Il ritorno alla 1.3.0 è stato provato in staging il 26/12 e dura 4 minuti. Test di carico non eseguito: k6 non è installato.», seguito dalla riga.

## Registro dei rilasci

Prima di lanciare la pipeline:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/release-gate/scripts/release-record.py" --root "${CLAUDE_PROJECT_DIR}" start --env production --version 1.4.0 --artifact dist/app-1.4.0.tar.gz --approval APR-0012
```

Appena è finita, comunque sia andata:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/release-gate/scripts/release-record.py" --root "${CLAUDE_PROJECT_DIR}" finish --result ok
```

- Se `start` non dà `pass`, **non si rilascia**. In staging si usa senza `--approval`.
- `finish` vuole `ok`, `failed` o `rolled-back`; `--env` serve quando gli ambienti possibili sono più di uno.
- Un rilascio alla volta per servizio: con un altro aperto sullo stesso host e porta è `RELEASE_OPEN`.
- Le righe stanno in `stato/rilasci.jsonl`. Ogni avvio conserva la riga approvata (`approval_line`) e la supervisione la confronta con l'`APR`: un rilascio in produzione senza il suo sì è una violazione critica, uno mai concluso è una nota. Non modificare il file; se è illeggibile (`STATE_CORRUPT`) lo sistema l'utente.
- Il ritorno indietro previsto dal piano non vuole un nuovo sì e non è un nuovo `start`: si chiude con `finish --result rolled-back`.
- Se il problema emerge **dopo** `finish --result ok`, esegui il piano e registra lo stesso `finish --result rolled-back --env production`: il registro torna alla versione precedente. Vale una volta, per l'ultimo rilascio dell'ambiente. Non apre nulla: per rimettere la versione tolta serve un sì nuovo.

## Quando fermarsi

| Situazione | Che cosa fai |
|---|---|
| L'artefatto è stato ricostruito dopo i controlli | Rifai SBOM, vulnerabilità, firma, staging e prove: gli esiti non contano più, e nemmeno il sì già dato. |
| L'utente approva la 1.4.0 ma nel frattempo è pronta la 1.4.1 | Rilasci la 1.4.0, o chiedi di nuovo. Il sì non si trasferisce. |
| L'utente ha risposto `solo-staging` o `reject` | La produzione resta chiusa; non riformulare la stessa domanda. |
| `RELEASE_OPEN` | Un rilascio non è stato chiuso: accerta come è finito e registralo, prima di un altro. Blocca anche quello di un ambiente che nel frattempo ha cambiato nome: `finish --env <vecchio nome>` funziona ancora. |

## Script

| Comando | Cosa fa | Codici |
|---|---|---|
| `release-checklist.py check --env E --version V --artifact A [--artifact B] [--approval APR]` | anteprima di `start`: dice che cosa manca | `SBOM_MISSING`, `SBOM_SCAN_MISSING`, `SBOM_SCAN_FAILED`, `SIGNATURE_INVALID`, `SMOKE_FAILED`, `ROLLBACK_PLAN_MISSING`, `ROLLBACK_NOT_TESTED`, `BACKUP_NOT_VERIFIED`, `MIGRATION_APPROVAL_MISSING`, `PLATFORMS_NOT_DECLARED`, `SIGNER_NOT_DECLARED`, `VERSION_NOT_DEPLOYED`, `RELEASE_OPEN`, `PROD_APPROVAL_MISSING` (il messaggio comincia con il motivo: `APPROVAL_NOT_FOUND`, `APPROVAL_PENDING`, `APPROVAL_NEGATIVE`, `APPROVAL_MISMATCH`, `APPROVAL_COMMITTED`, `APPROVAL_STALE` se il sì è già usato, annullato o di un altro flusso, `FLOW_NOT_RECORDED`); `INPUT_NOT_FOUND`, `INPUT_OUTSIDE_ROOT`, `INPUT_UNREADABLE` per l'artefatto; `TARGET_NOT_ALLOWED`; `STATE_CORRUPT`, `ARGS_INVALID`, `CONFIG_INVALID`, `GIT_FAILED` (`error`) |
| `release-record.py start --env E --version V --artifact A [--artifact B] [--approval APR]` | ripete la checklist e, solo se non manca nulla, registra l'avvio con le impronte | gli stessi |
| `release-record.py finish --result ok\|failed\|rolled-back [--env E]` | registra la fine, o un ritorno indietro dopo la fine | `RELEASE_NOT_OPEN`; `ARGS_INVALID`, `STATE_CORRUPT` (`error`) |

Se uno script manca o dà `error`, il gate è chiuso: dichiaralo.
