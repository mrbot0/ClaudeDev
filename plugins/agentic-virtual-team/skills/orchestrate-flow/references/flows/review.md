# Flusso `review`: revisione di codice esistente

Notazione: `→` dopo. "(non nel nucleo)" = agente non installato: si dichiara e si salta il passo. Nessuna approvazione obbligatoria: il flusso produce rilievi, non modifica il codice.

## Sequenza
`ContextKnowledge` → `ModelBudgetMeta` → revisori dalla tabella (a gruppi di al massimo 10) → `RefactoringSynthesizer` → `TestingRegression` → `PRGitOps`.

## Passi
1. **Contesto**: `ContextKnowledge` prepara le fette del codice da rivedere.
2. **Costo**: `ModelBudgetMeta` stima il costo della revisione (skill `budget-control`) e segnala se il budget è stretto.
3. **Revisori**: la skill `reviewer-routing` sceglie i revisori dal diff e da `routing.yaml`. Se sono più dei posti liberi, partono a gruppi in ordine di priorità; sicurezza e correttezza prima. Crea il pacchetto con `review-package.py --task W01-review`: senza, `OversightMonitor` non può controllare la scelta dei revisori.
4. **Sintesi**: `RefactoringSynthesizer` consolida i rilievi senza duplicati.
5. **Test**: `TestingRegression` esegue i test non ancora eseguiti sullo stesso codice.
6. **Pull request** (`W01-consegna`): `PRGitOps` prepara titolo, corpo e checklist, più i commenti se la pull request esiste già. I rilievi aperti non lo bloccano: chiude con `DONE_WITH_CONCERNS`. Su un ramo protetto o senza pull request consegna solo l'elenco. Push, apertura e commenti partono solo con un'approvazione `action` per ciascuna azione; senza, consegna all'utente il testo preparato e l'elenco dei rilievi.

## Chiusura
Rilievi consolidati e classificati (critici, importanti, minori), nessun revisore in errore non dichiarato, riepilogo consegnato all'utente.
