# Flusso `fix`: correzione di un bug

Notazione: `→` dopo. "(non nel nucleo)" = agente non installato: si dichiara e si salta il passo. Questo flusso non ha punti di approvazione obbligatori.

## Sequenza
`ContextKnowledge` → `DebuggingRCA` (non nel nucleo) → sviluppatore dell'area → `TestingRegression` → revisori dalla tabella (`reviewer-routing`) → `LessonsLearned` → `DecisionScribe`.

## Passi
1. **Contesto**: `ContextKnowledge` prepara la fetta dell'area del bug.
2. **Causa radice**: `DebuggingRCA` (non nel nucleo). Senza questo agente il passo si salta, lo si dichiara all'utente e si parte dal sintomo descritto: il test che riproduce il bug diventa il primo passo dello sviluppatore.
3. **Correzione**: lo sviluppatore dell'area lavora con `tdd-cycle` (prima un test che fallisce, poi la correzione), `dev-tracking` e `coordination-board`.
4. **Regressione**: `TestingRegression` sul diff della correzione.
5. **Revisione**: revisori scelti con `reviewer-routing`; ciclo di correzione entro i limiti.
6. **Lezione**: `LessonsLearned` registra che cosa ha causato il bug.
7. **Diario**: `DecisionScribe`.

## Chiusura
Test di riproduzione verde, nessuna regressione, nessun rilievo critico o importante aperto, lezione registrata.
