# Flusso `review`: revisione di codice esistente

Notazione: `→` dopo. "(non nel nucleo)" = agente non installato: si dichiara e si salta il passo. Nessuna approvazione obbligatoria: il flusso produce rilievi, non modifica il codice.

## Sequenza
`ContextKnowledge` → `ModelBudgetMeta` → revisori dalla tabella (a gruppi di al massimo 10) → `RefactoringSynthesizer` → `TestingRegression` → `PRGitOps` (non nel nucleo).

## Passi
1. **Contesto**: `ContextKnowledge` prepara le fette del codice da rivedere.
2. **Costo**: `ModelBudgetMeta` stima il costo della revisione (skill `budget-control`) e segnala se il budget è stretto.
3. **Revisori**: la skill `reviewer-routing` sceglie i revisori dal diff e da `routing.yaml`. Se sono più dei posti liberi, partono a gruppi in ordine di priorità; sicurezza e correttezza prima.
4. **Sintesi**: `RefactoringSynthesizer` consolida i rilievi senza duplicati.
5. **Test**: `TestingRegression` esegue i test non ancora eseguiti sullo stesso codice.
6. **Pull request**: `PRGitOps` (non nel nucleo). Senza questo agente consegna all'utente l'elenco dei rilievi.

## Chiusura
Rilievi consolidati e classificati (critici, importanti, minori), nessun revisore in errore non dichiarato, riepilogo consegnato all'utente.
