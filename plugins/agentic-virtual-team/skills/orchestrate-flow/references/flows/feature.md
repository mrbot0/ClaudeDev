# Flusso `feature`: nuova funzionalità

Notazione: `→` dopo, **[A]** approvazione obbligatoria, **[N]** notifica. "(non nel nucleo)" = agente non installato: si dichiara e si salta il passo.

## Sequenza
`ContextKnowledge` → `RequirementsElicitation` → `RequirementsQuality` **[A]** → `ArchitectureModeling` (solo verifica di impatto; se l'architettura cambia **[A]**) → `WavePlanner` (di solito 1-2 wave) → sviluppo per wave (fase 4 di `new-project`) → `AcceptanceTraceability` → `DecisionScribe`.

## Fasi
1. **Contesto**: `ContextKnowledge` aggiorna la fetta del progetto. Gate: nessuno.
2. **Requisiti** (`ProductLead`): `FeatureResearch` se la richiesta è "che cosa conviene aggiungere", `RequirementsElicitation`, `RequirementsQuality`, `UXDesign` se cambia l'interfaccia in modo rilevante. Gate `approval` con `requirements-gate`.
3. **Impatto sull'architettura** (`ArchitectureLead`): `ArchitectureModeling` verifica l'impatto. Se l'architettura non cambia, nessuna approvazione; se cambia, gate `approval`. Registra l'esito con `flow-profile.py fact --fact architecture_changed=true|false --by ArchitectureLead` prima del gate. Aggiungi `DomainModeling` se nascono nuove entità, `ThreatModeling` se si toccano accessi, dati personali, pagamenti, integrazioni esterne o confini di fiducia, `TechnologyAdvisor` per una nuova libreria o un nuovo servizio.
   **Cambio di architettura scoperto dopo, a piano o sviluppo avviati:** non avviare altro lavoro; registra il fatto con `fact --fact architecture_changed=true --change "<motivo>"`; torna ad `ArchitectureLead` e chiedi l'approvazione; poi rivedi il piano. L'audit segnalerà `GATE_SKIPPED`, perché il piano era partito prima del sì: è corretto. Riportalo all'utente e, se ferma il flusso, usa `resume`.
4. **Piano** (`DevelopmentLead`): `WavePlanner` (di solito 1-2 wave). Nessun punto di approvazione o notifica.
5. **Sviluppo**: per ogni wave come in `new-project`, con gate `wave_exit`.
6. **Accettazione** (`QualityLead`): `AcceptanceTraceability`, `DecisionScribe`.

## Chiusura
Requisiti approvati, wave tutte `done`, nessun rilievo critico o importante aperto, riepilogo aggiornato.
