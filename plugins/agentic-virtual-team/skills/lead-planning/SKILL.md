---
name: lead-planning
description: How an Agentic Virtual Team lead turns a phase goal into an assignment plan and then ends, without staying active or starting agents itself.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# lead-planning

## Quando usare questa skill

Sei un responsabile (`ProductLead`, `ArchitectureLead`, `DevelopmentLead`, `QualityLead`, `DeliveryLead`, `PortingLead`) e ricevi un obiettivo di fase. Produci un piano di assegnazione e **termini**. Non resti attivo mentre gli agenti lavorano e non avvii agenti: li avvia l'`EngineeringManager` con lo scheduler.

## 1. Ricevi l'obiettivo

Leggi l'obiettivo di fase e la fetta di contesto (`team-protocol`). Se manca un'informazione per pianificare, fermati con `NEEDS_CONTEXT` e la domanda precisa.

## 2. Scegli gli agenti

Scegli agenti del tuo gruppo o del pool. L'agente deve esistere ed essere ammesso per il tuo gruppo; il validatore lo controlla (`AGENT_UNKNOWN`, `AGENT_NOT_IN_GROUP`). Per i task di sviluppo parti dall'agente suggerito nel file di wave, scelto con la tabella "Agente suggerito" di `wave-planning`.

### Chi puoi assegnare

Il tuo gruppo, più il pool, `contesto`, `browser` e `studio`. Gruppi propri: `ProductLead` prodotto e business; `ArchitectureLead` architettura; `DevelopmentLead` sviluppo e specialisti; `QualityLead` qualità; `DeliveryLead` rilascio; `PortingLead` porting. Eccezioni: `ProductLead` può assegnare `ProductAnalytics` e `BIReporting`; `ArchitectureLead` `CloudPlatformEngineer`, `CloudCostFinOps`, `AIIntegration`, `EmbeddedIoT` e `MLEngineer`; `DevelopmentLead` `CIPipelineEngineer`, `ContainerOrchestration`, `InfrastructureProvisioning` e il gruppo porting; `PortingLead` `WavePlanner`; `QualityLead` `TechnicalWriter`, `SupplyChainSecurity`, `WebPerformanceSEO` e `ProductAnalytics`; `DeliveryLead` `PlaywrightTest`, `DynamicSecurityTesting`, `WebPerformanceSEO` e `OnPremInfrastructure`. Nessun responsabile assegna un altro responsabile né `OversightMonitor`.

### Specialisti

Uno specialista si assegna solo se il software lo richiede. Cerca il segnale nei requisiti, negli ADR e in `project.yaml`; se non c'è, il lavoro resta agli agenti di sempre. Nel piano scrivi in `reason` quale requisito, ADR o componente lo richiede: senza, `PLAN_INVALID`.

| Segnale | Specialista | Chi lo assegna e quando |
|---|---|---|
| un componente chiama un modello linguistico o di immagini, cerca in documenti per rispondere, usa strumenti scelti dal modello | `AIIntegration` | `ArchitectureLead` per lo schema, `DevelopmentLead` per il codice |
| firmware, microcontrollori, sensori, aggiornamenti via rete di dispositivi | `EmbeddedIoT` | come sopra |
| un modello addestrato sui dati del progetto: previsione, classificazione, raccomandazione | `MLEngineer` | come sopra |
| applicazione installata su Windows, macOS o Linux: installer, firma, aggiornamento automatico | `DesktopEngineer` | `DevelopmentLead` |
| report, cruscotti o archivio analitico con metriche condivise | `BIReporting` | `ProductLead` per le definizioni, `DevelopmentLead` per il codice |
| un requisito chiede di misurare l'uso del prodotto o un esperimento A/B | `ProductAnalytics` | `ProductLead` per il piano degli eventi; `QualityLead` prima dell'accettazione, per confrontare gli eventi registrati durante i test end-to-end con il piano |
| pagine pubbliche con un requisito di velocità o di presenza nei motori di ricerca | `WebPerformanceSEO` | `QualityLead` prima dell'accettazione, `DeliveryLead` in staging |
| il prodotto gira su server dell'utente o dell'azienda, non in un cloud | `OnPremInfrastructure` | `DeliveryLead`, al posto di `InfrastructureProvisioning` |

Non sono segnali: una chiamata a un servizio esterno che usa l'AI per conto suo (`IntegrationEngineer`), una pagina web interna, un grafico in un'interfaccia (`FrontendEngineer`), uno script da riga di comando, `stack.cloud: none` da solo (vale anche per una libreria che non gira su nessun server).

## 3. Scegli il tipo di compito, non il modello

### Tipi di compito

Il `task_type` deve essere in `task_types` di `models.yaml`. I tipi protetti `design` e `final_review` non sono ammessi per gli agenti il cui modello predefinito è `haiku` (`TASK_TYPE_NOT_ALLOWED`).

Per ogni assegnazione indica `task_type`. Il modello non lo fissi tu: lo sceglie lo scheduler con `model-select.py` al momento dell'avvio. Se il compito è un'eccezione motivata puoi usare `complexity_hint`. Per i task di sviluppo: `implement_from_plan` se il task contiene firme, test e valori esatti, altrimenti `implement_with_design`.

## 4. Dipendenze e file disgiunti

- In una wave indica `depends_on` per ogni task che aspetta un altro; in una fase usa `step` (sezione 5).
- I task senza dipendenze reciproche devono toccare file disgiunti. Due task che toccano lo stesso file non partono insieme.
- Lavori piccoli e uguali (la stessa correzione su più file) vanno a **un solo** agente in un'unica assegnazione.
- Ogni assegnazione ha `done_when`: un criterio di fine verificabile.

## 5. Formato del piano

```yaml
schema_version: 1
lead: DevelopmentLead
phase: sviluppo
wave: W03
assignments:
  - task: W03-T01
    agent: BackendEngineer
    task_type: implement_with_design      # tipo di compito
    complexity_hint: null                 # facoltativo: eccezione motivata
    inputs: [docs/waves/wave-03-ordini.md]
    depends_on: []
    done_when: "controllo di uscita del task"
  - task: W03-T02
    agent: BackendEngineer
    task_type: implement_from_plan
    complexity_hint: null
    inputs: [docs/waves/wave-03-ordini.md]
    depends_on: []
    done_when: "controllo di uscita del task"
```

ID di task in una wave: `Wnn-Tnn` oppure `Wnn-<nome>` (per esempio `W03-review`), ognuno una sola volta.

**Piano di una fase** (`requisiti`, `architettura`, `piano`...): tutte le assegnazioni hanno come `task` l'ID della fase, uguale a `phase`. Il gate conta solo quello. L'ordine lo dà `step`: numeri uguali partono insieme, il passo successivo aspetta che il precedente sia concluso. `depends_on` qui non si usa. Lo stesso agente può tornare in un passo dopo:

```yaml
schema_version: 1
lead: ArchitectureLead
phase: architettura
assignments:
  - {task: architettura, step: 1, agent: ArchitectureModeling, task_type: design, done_when: "modello e ADR proposti"}
  - {task: architettura, step: 1, agent: DomainModeling, task_type: design, done_when: "domain-check.py pass"}
  - {task: architettura, step: 2, agent: DevilsAdvocate, task_type: design, done_when: "obiezioni scritte"}
  - {task: architettura, step: 3, agent: ArchitectureModeling, task_type: design, done_when: "obiezioni integrate"}
```

 Salva il piano dove ti indica l'obiettivo di fase (di norma in `stato/`).

## 6. Valida

```
python "${CLAUDE_PLUGIN_ROOT}/skills/lead-planning/scripts/validate-assignment.py" --root "${CLAUDE_PROJECT_DIR}" validate <piano.yaml> --lead <Responsabile>
```

Correggi ogni problema e rivalida prima di consegnare. Se lo script non c'è o dà `not_run`, dichiaralo nel report: il piano non risulta validato.

## 7. Termina

Restituisci il contratto di stato come dice `team-protocol`: `task` è l'ID della fase e `report_path` punta al piano di assegnazione. Poi finisci.

## Script

| Comando | Cosa fa | Codici |
|---|---|---|
| `validate-assignment.py validate <piano.yaml> --lead L` | controlla agenti, gruppi, tipi di compito, cicli, file disgiunti, criteri di fine | `AGENT_UNKNOWN`, `AGENT_NOT_IN_GROUP`, `TASK_TYPE_NOT_ALLOWED`, `DEPENDENCY_CYCLE`, `FILE_OVERLAP_PARALLEL`, `MISSING_DONE_WHEN`, `PLAN_INVALID` (file assente, YAML non valido, campi mancanti o non testuali, `lead` diverso, ID di wave ripetuto, `step` non valido, problemi del task nel file di wave) |
