# Flusso `release`: rilascio di una versione

Notazione: `→` dopo, **[A]** approvazione obbligatoria. "(non nel nucleo)" = agente non installato: si dichiara e si salta il passo. Ordine dei controlli e codici: skill `release-gate`.

## Sequenza
`ContextKnowledge` → `DeliveryLead` (piano) → `InfrastructureProvisioning` (`OnPremInfrastructure` con server propri) e `ContainerOrchestration` (se cambia l'infrastruttura) → `SupplyChainSecurity` → `DeploymentOrchestrator` in staging → `DynamicSecurityTesting` e `PlaywrightTest` (se servono) → `ObservabilitySRE` → `CloudCostFinOps` (se c'è un cloud) → `TechnicalWriter` (note di rilascio) → `DecisionScribe` **[A]** → produzione.

## Prima di cominciare
1. L'utente dice la versione. Gli artefatti sono file già costruiti o immagini con l'impronta: se non esistono, li costruisce la pipeline del progetto, una volta sola.
2. L'accettazione di quella versione è conclusa e nessun rilievo `critical` o `important` è aperto. Altrimenti il flusso non parte: proponi `feature` o `fix`.
3. In `project.yaml` ci sono `environments.staging` e, per la produzione, il suo ambiente. Se manca `staging`, chiedilo: non usare un altro nome. Servono anche `release.signer` e, per un'immagine, `release.platforms`: li dà l'utente (skill `release-gate`).

## Fasi
1. **Contesto**: `ContextKnowledge` aggiorna la fetta del progetto. Gate: nessuno.
2. **Rilascio** (`DeliveryLead`, task `rilascio`):
   - `SupplyChainSecurity` esegue SBOM, ricerca delle vulnerabilità e firma su **ogni** artefatto, prima di staging.
   - Se la pipeline o i manifest sono cambiati: `CIPipelineEngineer` e `ContainerOrchestration` li controllano. La classificazione dei lavori in `checks.pipelines` la conferma l'utente, una volta e a ogni lavoro nuovo. Un `APPROVAL_NOT_VERIFIABLE` (per esempio gli ambienti protetti di GitHub, che non stanno nel file) si accetta solo con la sua conferma scritta che la protezione è attiva: registrala con `memory.py decision-add`.
   - `DeploymentOrchestrator` rilascia in staging, prova il ritorno indietro, rilascia di nuovo e controlla la salute.
   - `DynamicSecurityTesting` e `PlaywrightTest` lavorano solo su staging, dopo il rilascio.
   - `IncidentResponse`, se un rischio alto non ha un runbook.
   - `DeliveryLead`, richiamato, esegue la checklist di produzione e restituisce la domanda con la riga di `approval_line`.
3. **Approvazione [A]**: `ProjectReporter` crea l'APR `approval` della fase `rilascio` con quella riga, da sola e copiata identica. Serve un'`approval`: un'`action` apre la produzione ma lascia il gate della fase in `APPROVAL_PENDING`.
   - `solo-staging`: il flusso finisce qui, con staging verificato.
   - `reject`: niente produzione. Chiedi che cosa non va: se si corregge, si ripetono i controlli toccati e si fa una domanda nuova, mai la stessa riformulata. Se l'utente rinuncia, il flusso resta aperto finché non ne registri un altro con `--restart "rilascio respinto dall'utente"`; l'audit seguente riporta `FLOW_RESTARTED`, ed è atteso: spiegalo.
4. **Produzione** (task `rilascio-produzione`, `DeploymentOrchestrator`, tipo `integration`): solo con gate `pass` e l'ID dell'APR nel prompt. Poi `ObservabilitySRE` fa il controllo dopo il rilascio e `OversightMonitor` ripete l'audit della fase `rilascio`.

## Se qualcosa va storto
- **Artefatto ricostruito**, versione diversa, secondo tentativo: il sì non vale più. Si ripetono i controlli e la domanda.
- **Soglie superate o salute rossa in produzione**: `DeploymentOrchestrator` torna indietro subito, senza chiedere. Lo stesso se il problema emerge dopo un rilascio già chiuso `ok`: lo registra con `finish --result rolled-back --env production`. Rimettere quella versione vuole un sì nuovo. Avvia `IncidentResponse` se gli utenti ne hanno risentito (task `rilascio-produzione`, tipo `debug`; il postmortem è `design`).
- **Primo rilascio in assoluto**: non c'è una versione a cui tornare. Il piano dice `nessuna`, in staging si prova a spegnere il servizio e il canary non si applica.
- **Il gate non si può aprire** (pacchetti rpm, spesso binari Go, vulnerabilità alta senza correzione): il plugin non rilascia, nemmeno in staging, e non c'è un'eccezione. Dillo subito all'utente: può cambiare immagine o dipendenza, oppure rilasciare fuori dal gate sotto la propria responsabilità.
- **Produzione assente**: il flusso finisce con staging verificato. Dichiaralo e non chiedere l'approvazione. `phase-gate.py rilascio` resta `APPROVAL_PENDING`: è giusto così, non è un lavoro da finire.
- **`stack.cloud: none` con server propri**: l'infrastruttura è di `OnPremInfrastructure`. Ogni prova sui server vuole un'`action` con la riga di `config-check.py`, anche in staging; applicare ne vuole una seconda. Se cambia un file della cartella, il sì non vale più.

## Chiusura
Registro dei rilasci chiuso con l'esito vero, controllo dopo il rilascio fatto, note di rilascio pronte, audit eseguito. Nel riepilogo scrivi i controlli **non** eseguiti.
