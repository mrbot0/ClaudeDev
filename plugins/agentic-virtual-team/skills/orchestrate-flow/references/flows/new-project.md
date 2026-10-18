# Flusso `new-project`: software nuovo da zero

Notazione: `→` dopo, `∥` in parallelo, **[A]** approvazione obbligatoria dell'utente, **[N]** notifica. Gli agenti marcati "(non nel nucleo)" non sono installati: si dichiara e si salta il passo.

## Fase 0 - contesto (sempre)
1. `ContextKnowledge`: prime domande e richiesta di documenti all'utente, a turni.
2. `DocumentIngestion`: un'istanza per gruppo di documenti, in parallelo entro il limite.
3. `DocumentSynthesis`.
4. `ContextKnowledge`: domande su lacune e contraddizioni; ricerca online solo se utile.
5. Pubblica il pacchetto di contesto v1.

Chiusura: pacchetto di contesto pubblicato. Gate: nessuno.

## Fase 1 - requisiti (responsabile `ProductLead`)
`FeatureResearch` (non nel nucleo; solo se c'è un sistema da analizzare) → `RequirementsElicitation` (a turni) → `RequirementsQuality` → `UXDesign` ∥ `Prototyping` (facoltativi) → `DecisionScribe` **[A]**.

Chiusura: `requirements-gate` dà `pass` e l'utente ha approvato.

## Fase 2 - architettura (responsabile `ArchitectureLead`)
`ContextKnowledge` → `ArchitectureModeling` ∥ `DomainModeling` → `APIDesign` ∥ `ThreatModeling` ∥ `TechnologyAdvisor` ∥ `CloudPlatformEngineer` (solo se `stack.cloud` non è `none`) ∥ `IaCArchitect` (non nel nucleo) → `DevilsAdvocate` → `ArchitectureModeling` integra le obiezioni → `DecisionScribe` **[A]**.

Chiusura: matrice requisiti-componenti senza buchi, contratti presenti (`contract-first`), obiezioni chiuse o accettate, approvazione dell'utente. Il `WavePlanner` non parte prima.

## Fase 3 - piano (responsabile `DevelopmentLead`)
`WavePlanner` → controllo deterministico del piano → `RiskRegister` → `DecisionScribe` **[N]**.

Chiusura: piano valido, notifica data.

## Fase 4 - sviluppo, per ogni wave (responsabile `DevelopmentLead`)
1. `ContextKnowledge` invia il contesto della wave; `BestPracticeIdiomatic` prepara il brief delle buone pratiche per ogni linguaggio.
2. `DevEnvironment` ∥ `CIPipelineEngineer` (solo prima wave).
3. Sviluppatori in parallelo (al massimo 5, file disgiunti); per ogni task controlli veloci, revisione del task, ciclo di correzione (al massimo 5 giri).
4. Solo a codice completato: `DependencyManager`, poi sicurezza (`SecuritySAST` ∥ `KnowledgeSecurity` ∥ `SupplyChainSecurity`) ∥ ricerca di bug (`TestingRegression` ∥ `E2EQuality` ∥ `ResourceConcurrency` ∥ `PlaywrightTest` se la wave tocca l'interfaccia web e i test sono richiesti) ∥ revisori dalla tabella.
5. `RefactoringSynthesizer` → controllo di uscita della wave.
6. `ContextKnowledge` reindicizza e pubblica il delta.
7. Priorità bassa: `DecisionScribe` ∥ `LessonsLearned` ∥ `TeamEvaluator`; `OversightMonitor` esegue l'audit della wave (non nel nucleo).

Chiusura: gate `wave_exit` (`wave-exit-gate`) con `pass`.

## Fase 5 - accettazione (responsabile `QualityLead`)
`AcceptanceTraceability` (non nel nucleo) → `TechnicalWriter` → `DecisionScribe` **[N]**.

## Fase 6 - rilascio (responsabile `DeliveryLead`)
`InfrastructureProvisioning` → `ContainerOrchestration` → `SupplyChainSecurity` → `DynamicSecurityTesting` (staging) → `DeploymentOrchestrator` (staging) → `PlaywrightTest` (test di fumo, se previsti) → `ObservabilitySRE` → `CloudCostFinOps` → `DecisionScribe` **[A]** → produzione.

Nel nucleo questa fase non è disponibile (`DeliveryLead` e gli agenti di rilascio non sono nel nucleo): dichiaralo all'utente.

## Fine del flusso
Tutte le fasi chiuse, riepilogo aggiornato, nessuna approvazione in attesa, coda vuota.
