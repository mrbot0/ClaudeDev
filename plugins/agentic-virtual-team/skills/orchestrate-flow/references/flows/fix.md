# Flusso `fix`: correzione di un bug

Notazione: `→` dopo. "(non nel nucleo)" = agente non installato: si dichiara e si salta il passo. Questo flusso non ha punti di approvazione obbligatori.

## Sequenza
`ContextKnowledge` → `DebuggingRCA` (non nel nucleo) → sviluppatore dell'area → `TestingRegression` → revisori dalla tabella (`reviewer-routing`) → `LessonsLearned` → `DecisionScribe`.

## ID dei task
Il flusso lavora nella wave `W01`: sviluppatore `W01-T01`, revisioni `W01-review`, `ContextKnowledge` `contesto`. `DebuggingRCA` (non nel nucleo) è saltato con ruling. Tipi di compito: sviluppatore `implement_from_plan` (o `debug` se il piano lo indica), revisori `review` o `review_small_diff` (tabella in `orchestrate-flow`).

## Passi
1. **Contesto**: `ContextKnowledge` prepara la fetta dell'area del bug.
2. **Causa radice**: `DebuggingRCA` (non nel nucleo). Senza questo agente il passo si salta e lo si dichiara all'utente (vedi `orchestrate-flow`, Agenti non installati).
3. **Correzione** (`W01-T01`): lo sviluppatore dell'area lavora con `tdd-cycle` (prima un test che fallisce, poi la correzione), `dev-tracking` e `coordination-board`.
4. **Regressione**: `TestingRegression` sul diff della correzione.
5. **Revisione** (`W01-review`): revisori scelti con `reviewer-routing`; ciclo di correzione entro i limiti.
6. **Lezione**: `LessonsLearned` registra che cosa ha causato il bug.
7. **Diario**: `DecisionScribe`.

## Chiusura
Test di riproduzione verde, nessuna regressione, nessun rilievo critico o importante aperto, lezione registrata.
