# Backend Node

Da leggere solo se lo stack del progetto è Node (JavaScript o TypeScript). Prima di usarlo controlla `project.yaml` e il brief delle buone pratiche della wave: se dicono altro, vincono loro.

## Struttura

- Ingresso: route o controller (Express, Fastify, NestJS). Solo validazione della forma e chiamata al servizio.
- Servizio: funzioni o classi senza dipendenza dal framework web.
- Accesso ai dati: client o repository passato al servizio, non importato come singleton nascosto.

## Convenzioni

- TypeScript con `strict` attivo, se il progetto lo usa. Niente `any` senza motivo scritto.
- Validazione dei dati in ingresso con uno schema (per esempio Zod o JSON Schema) al confine dell'ingresso.
- Importi di denaro in centesimi interi, mai numeri decimali in virgola mobile.
- Codice asincrono con `async`/`await`; ogni promessa è attesa o gestita. Mai promesse lasciate libere.
- Date in formato ISO 8601 con fuso.
- Libreria standard e API integrate prima di nuove dipendenze (`overengineering-guardrails`). Una dipendenza nuova si annuncia nel `summary` "tramite il manager".

## Errori

- Classi di errore di dominio che estendono `Error`, con codice e causa.
- Mappatura sugli errori dell'API in un solo punto (middleware o filtro di errori).
- Mai `catch` vuoto; mai rilanciare perdendo la causa.

## Log

- Un logger strutturato (per esempio pino) con campi con nome. Nessun `console.log` nel codice di produzione.
- Mai password, token o dati personali nei log.

## Configurazione

- Variabili d'ambiente lette in un unico modulo, validate all'avvio.
- Nessun valore predefinito per segreti.

## Test

- Il framework di test del progetto (per esempio Vitest o Jest); nome del test con l'ID del requisito.
- Test indipendenti tra loro; database di test pulito a ogni test.
- Simula solo i confini (rete, orologio), mai il codice sotto test.

## Controlli

Il livello 1 usa di norma `prettier` ed `eslint`; il livello 2 esegue i test. Se uno strumento non è installato, dichiaralo nel report.
