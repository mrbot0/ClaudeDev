# Esempi di requisiti non funzionali misurabili

Ogni NFR ha categoria, misura con numero e unità, e metodo di verifica. Gli esempi sono ipotesi di partenza: l'utente conferma i valori.

| Categoria | Misura | Come si verifica |
|---|---|---|
| prestazioni | 95° percentile ≤ 300 ms per l'elenco ordini con 50 utenti contemporanei | test di carico in staging |
| prestazioni | importazione di 10000 righe in ≤ 60 s | test automatico con dati di prova |
| sicurezza | nessuna vulnerabilità di gravità alta o critica aperta al rilascio | scansione delle dipendenze e analisi statica nella pipeline |
| sicurezza | blocco dell'account dopo 5 accessi falliti in 10 minuti | test automatico dell'autenticazione |
| disponibilità | 99,9% mensile, cioè al più 43 minuti di fermo al mese | monitoraggio in produzione |
| usabilità | un nuovo utente completa l'ordine in ≤ 3 minuti senza aiuto | prova con 5 utenti |
| accessibilità | conformità WCAG 2.2 livello AA, contrasto del testo ≥ 4,5:1 | verifica automatica più revisione manuale |
| privacy | i dati personali sono cancellati entro 30 giorni dalla richiesta | test dell'operazione di cancellazione |
| manutenibilità | copertura dei test ≥ 80% sulla logica di dominio | rapporto di copertura nella pipeline |
| portabilità | funziona sugli ultimi 2 rilasci di Chrome, Firefox, Safari | test end-to-end sui browser |
| conformità | registro degli accessi conservato per 12 mesi | revisione della configurazione |

## Valore di riferimento quando l'utente non sa

Scrivi il valore come ipotesi, con lo stato `da chiarire`, e spiega perché: "95° percentile ≤ 500 ms per pagine interne, tipico per applicazioni gestionali. Lo confermi?"

## Errori comuni

- "Veloce", "sicuro", "scalabile" senza numero: non è un NFR.
- Un numero senza unità o senza condizioni (utenti, dati, ambiente).
- Nessun metodo di verifica.
