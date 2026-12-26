# Modello di pacchetto: requisiti

Destinatario: `RequirementsElicitation` e `RequirementsQuality`. Serve a fare domande migliori e a non ripetere ciò che i documenti già dicono.

Frontmatter: `type: context`, `audience: requisiti`, `built_from.sources` con le fonti usate, `version` del pacchetto.

Ogni affermazione porta la citazione `[S:SRC-nnnn p.N]`. Le sezioni sono quelle del pacchetto di contesto (00 §3.7), con questo taglio.

## Sintesi del progetto

Cinque righe al massimo: scopo, chi lo usa, perché nasce.

## Attori

Tabella: attore · ruolo · cosa fa o vuole ottenere · fonte. Distingui utenti finali, amministratori, sistemi esterni.

## Processi

Per ogni processo: nome, passi nell'ordine in cui le fonti li descrivono, attori coinvolti, eccezioni citate. Se un passo manca, non inventarlo: va in `Domande aperte`.

## Regole

Regole di dominio e di business, una per riga: condizione, esito, eccezioni, fonte. Riporta numeri, soglie e date identici alla fonte.

## Glossario

Termine · definizione nelle parole delle fonti · fonte. Segnala i termini usati con significati diversi in fonti diverse.

## Vincoli

Solo quelli che toccano cosa deve fare il software: normative, politiche aziendali, integrazioni obbligate.

## Indizi di requisiti non funzionali

Frasi delle fonti su prestazioni, sicurezza, disponibilità, accessibilità, privacy. Citale così come sono, senza renderle misurabili: lo fa `RequirementsQuality` con l'utente.

## Decisioni approvate

Decisioni già prese che i requisiti devono rispettare, con ID.

## Contraddizioni

Ogni contraddizione tra fonti su attori, processi o regole: le due versioni con le citazioni. Sono domande da fare all'utente.

## Domande aperte

Cosa manca per scrivere i requisiti, raggruppato per processo. Non ripetere domande già fatte nelle risposte di contesto (`contesto/intake/`).
