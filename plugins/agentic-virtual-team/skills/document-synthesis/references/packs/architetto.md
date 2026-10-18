# Modello di pacchetto: architetto

Destinatario: `ArchitectureModeling` e gli agenti della fase di architettura. Serve a decidere la struttura del sistema.

Frontmatter: `type: context`, `audience: architetto`, `built_from.sources` con le fonti usate, `version` del pacchetto.

Ogni affermazione porta la citazione `[S:SRC-nnnn p.N]`. Le sezioni sono quelle del pacchetto di contesto (00 §3.7), con questo taglio.

## Sintesi del progetto

Cinque righe al massimo: scopo del sistema, utenti principali, ambito. Niente storia del progetto.

## Vincoli

Tutto ciò che restringe la scelta, uno per riga con la citazione:

- tecnologie imposte o vietate;
- infrastruttura esistente e ambienti;
- budget e tempi;
- normative e requisiti di conformità;
- competenze del team di esercizio.

## Volumi

- utenti, utenti contemporanei, picchi;
- quantità di dati, crescita, conservazione;
- messaggi o transazioni per unità di tempo.

Solo numeri presenti nelle fonti, identici all'originale e con unità. Un volume mancante va in `Domande aperte`, non si stima.

## Integrazioni

Tabella: sistema esterno · direzione dei dati · formato o protocollo · frequenza · autenticazione · limiti noti · fonte.

## Requisiti di qualità

Indizi di requisiti non funzionali: prestazioni, disponibilità, sicurezza, privacy, accessibilità, manutenibilità, osservabilità. Riporta quello che dicono le fonti, con la citazione. Non trasformarli in requisiti: lo fa `RequirementsElicitation`.

## Glossario

Solo i termini che cambiano una decisione di architettura.

## Decisioni approvate

Decisioni già prese (`DEC`, `ADR`) che l'architetto deve rispettare, con ID e stato `active`.

## Contratti e codice esistente

Contratti già in vigore (API, modello dati, nomi condivisi) e, se c'è un repository, i moduli e le dipendenze rilevanti dall'indice del codice.

## Contraddizioni

Ogni contraddizione tra fonti che tocca vincoli, volumi o integrazioni: le due versioni con le citazioni, senza sceglierne una.

## Domande aperte

Informazioni attese e assenti che servono all'architettura, in ordine di impatto sulla decisione.
