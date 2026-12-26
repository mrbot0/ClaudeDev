# Lista di controllo: progetto di porting

Voci da chiedere al primo turno. Per ognuna chiedi il documento, il link o la risposta.

## Voci comuni

- Documenti: specifiche, offerte, verbali, fogli di calcolo, presentazioni, normative di riferimento.
- Repository esistenti (frontend, backend, infrastruttura) e come accedervi in sola lettura.
- Sistemi e ambienti esistenti: sviluppo, staging, produzione.
- Accessi in sola lettura (mai credenziali scritte in chat: indica come l'utente li fornisce).
- Vincoli: budget, tempi, tecnologie imposte o vietate, infrastruttura esistente.
- Persone e ruoli: committente, utenti finali, chi approva, chi gestisce l'esercizio.
- Glossario del dominio.

## Voci tipiche del porting

- Sistema sorgente: tecnologia, versioni, sistema operativo, dipendenze e librerie di terze parti.
- Sistema di destinazione: tecnologia, piattaforma, versioni e vincoli imposti.
- Codice e build esistenti: repository, procedura di compilazione, strumenti, parti non più mantenute.
- Test esistenti: tipo, copertura, esito attuale, dati di prova disponibili.
- Dati da migrare: archivi, volumi, formati, qualità e regole di trasformazione.
- Comportamenti da conservare: funzioni, regole di calcolo, difetti noti da mantenere o da correggere.
- Funzioni da non portare: parti dismesse o da riprogettare.
- Integrazioni con altri sistemi: interfacce, protocolli, formati di scambio da mantenere.
- Finestre di fermo: periodi in cui il sistema può essere fermato, durata massima, piano di ritorno indietro.
- Criteri di equivalenza: come si decide che il nuovo sistema si comporta come il vecchio, chi lo verifica.
- Passaggio in esercizio: convivenza dei due sistemi, data di spegnimento del vecchio.
