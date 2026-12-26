# Esempi di scenari dei requisiti di qualità

Ogni scenario ha stimolo, ambiente, risposta attesa e misura, e cita il requisito non funzionale da cui nasce.

| Requisito | Stimolo | Ambiente | Risposta attesa | Misura |
|---|---|---|---|---|
| NFR-0004 prestazioni | 50 utenti contemporanei aprono l'elenco ordini | produzione, carico normale | l'elenco compare | 95° percentile ≤ 300 ms |
| NFR-0007 disponibilità | un'istanza dell'applicazione si ferma | produzione, ora di punta | le richieste passano alle altre istanze | nessuna richiesta persa oltre 5 s |
| NFR-0009 sicurezza | un utente prova a leggere gli ordini di un altro cliente | produzione | la richiesta è rifiutata e registrata | 0 accessi riusciti nei test di autorizzazione |
| NFR-0011 scalabilità | il traffico passa da 100 a 1000 richieste al minuto in un'ora | produzione | il sistema aggiunge capacità | latenza entro il limite di NFR-0004 |
| NFR-0013 manutenibilità | uno sviluppatore aggiunge un campo a un ordine | sviluppo | modifica in un solo modulo | ≤ 2 moduli toccati, test verdi |
| NFR-0015 costi | il carico resta nella media prevista | produzione | il costo resta nel limite | ≤ 400 euro al mese |
| NFR-0017 privacy | un cliente chiede la cancellazione dei suoi dati | produzione | i dati sono cancellati da tutti i componenti | entro 30 giorni |

## Come scriverli

1. Parti da un NFR approvato. Se manca la misura, chiedila a `RequirementsElicitation` tramite il manager: non inventarla.
2. Una riga per scenario, con numeri e unità.
3. Se due scenari sono in conflitto, segnalalo: è un compromesso da presentare all'utente.
