# Flusso `feature`: nuova funzionalità

Notazione: `→` dopo, **[A]** approvazione obbligatoria, **[N]** notifica. "(non nel nucleo)" = agente non installato: si dichiara e si salta il passo.

## Sequenza
`ContextKnowledge` → `RequirementsElicitation` → `RequirementsQuality` **[A]** → `ArchitectureModeling` (solo verifica di impatto; se l'architettura cambia **[A]**) → `WavePlanner` (di solito 1-2 wave) → sviluppo per wave (fase 4 di `new-project`) → `AcceptanceTraceability` (non nel nucleo) → `DecisionScribe`.

## Fasi
1. **Contesto**: `ContextKnowledge` aggiorna la fetta del progetto. Gate: nessuno.
2. **Requisiti** (`ProductLead`): richiesta piccola = piano ridotto, solo `RequirementsElicitation` (un turno) e `RequirementsQuality`. Gate `approval` con `requirements-gate`.
3. **Impatto sull'architettura** (`ArchitectureLead`): `ArchitectureModeling` verifica l'impatto. Se l'architettura non cambia, nessuna approvazione; se cambia, gate `approval`.
4. **Piano** (`DevelopmentLead`): `WavePlanner`, controllo del piano, notifica.
5. **Sviluppo**: per ogni wave come in `new-project`, con gate `wave_exit`.
6. **Accettazione** (`QualityLead`): `AcceptanceTraceability` (non nel nucleo), `DecisionScribe`.

## Chiusura
Requisiti approvati, wave tutte `done`, nessun rilievo critico o importante aperto, riepilogo aggiornato.
