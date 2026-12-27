# Flusso `fix`: correzione di un bug

Notazione: `→` dopo. "(non nel nucleo)" = agente non installato: si dichiara e si salta il passo. Questo flusso non ha punti di approvazione obbligatori.

## Sequenza
`ContextKnowledge` → `DebuggingRCA` → `DevelopmentLead` → sviluppatore dell'area → `TestingRegression` → revisori dalla tabella (`reviewer-routing`) → `LessonsLearned` → `DecisionScribe`.

## ID dei task
Il flusso lavora nella wave `W01`: sviluppatore `W01-T01`, revisioni `W01-review`, `ContextKnowledge` `contesto`, `DebuggingRCA` `W01-rca`. Tipi di compito: `DebuggingRCA` `debug`; sviluppatore `implement_from_plan` (o `debug` se il piano lo indica), revisori `review` o `review_small_diff` (tabella in `orchestrate-flow`).

Qui non c'è un file di wave: il brief dello sviluppatore è il report di `DebuggingRCA`, quindi `task-brief.py` e `plan-drift.py` non si usano e `report-check.py` avvisa con `DRIFT_NOT_CHECKED`, che in questo flusso è atteso.

## Passi
1. **Contesto**: `ContextKnowledge` prepara la fetta dell'area del bug.
2. **Causa radice** (`W01-rca`): `DebuggingRCA` riproduce il bug con un test che fallisce, trova la causa e la prova. Non corregge: il test, non ancora in un commit, e la causa passano allo sviluppatore.
3. **Correzione** (`W01-T01`): lo sviluppatore dell'area parte dal test rosso di `DebuggingRCA`, lavora con `tdd-cycle`, `dev-tracking` e `coordination-board` e mette test e correzione nello stesso commit. Lo sceglie `DevelopmentLead`, che chiude la fase.
4. **Regressione**: `TestingRegression` sul diff della correzione.
5. **Revisione** (`W01-review`): revisori scelti con `reviewer-routing`; ciclo di correzione entro i limiti.
6. **Lezione**: `LessonsLearned` registra che cosa ha causato il bug.
7. **Diario**: `DecisionScribe`.

## Chiusura
Test di riproduzione verde, nessuna regressione, nessun rilievo critico o importante aperto, lezione registrata.
