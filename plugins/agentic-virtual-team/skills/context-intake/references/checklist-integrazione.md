# Lista di controllo: progetto di integrazione

Voci da chiedere al primo turno. Per ognuna chiedi il documento, il link o la risposta.

## Voci comuni

- Documenti: specifiche, offerte, verbali, fogli di calcolo, presentazioni, normative di riferimento.
- Repository esistenti e come accedervi in sola lettura.
- Sistemi e ambienti esistenti: sviluppo, collaudo, produzione.
- Accessi in sola lettura (mai credenziali scritte in chat: indica come l'utente li fornisce).
- Vincoli: budget, tempi, tecnologie imposte o vietate, infrastruttura esistente.
- Persone e ruoli: referente di ogni sistema coinvolto, chi approva, chi gestisce l'esercizio.
- Glossario del dominio.

## Voci tipiche dell'integrazione

- Sistemi da collegare: nome, versione, fornitore, responsabile, direzione dei dati.
- Documentazione delle interfacce di ogni sistema: API, file, code di messaggi, database condivisi.
- Ambienti di prova di ogni sistema e dati di esempio.
- Formati e codifiche dei dati scambiati; schemi, esempi di messaggi reali.
- Volumi: messaggi o record per giorno, picchi, dimensioni massime.
- Frequenza e modalità: tempo reale, a lotti, a evento; finestre orarie.
- Autenticazione e autorizzazione tra i sistemi; chi emette e ruota le credenziali.
- Regole di corrispondenza tra i dati (chiavi, codici, anagrafiche) e chi le custodisce.
- Gestione degli errori attesa: ripetizioni, coda dei messaggi non consegnati, avvisi.
- Garanzie richieste: ordine, nessuna perdita, nessun doppione, tracciabilità.
- Limiti dei sistemi: quote di chiamate, finestre di manutenzione, fine supporto.
- Rete: firewall, VPN, indirizzi autorizzati, ambienti isolati.
- Monitoraggio esistente e accordi di livello di servizio.
- Dati personali scambiati e basi di legittimità.
