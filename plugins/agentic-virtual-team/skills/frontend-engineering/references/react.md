# Frontend React

Da leggere solo se il framework del progetto è React. Prima di usarlo controlla `project.yaml` e il brief delle buone pratiche della wave: se dicono altro, vincono loro.

## Componenti

- Componenti funzione con Hook. Un componente per file, nome in `PascalCase`.
- Proprietà (`props`) tipizzate (TypeScript, se il progetto lo usa). Poche proprietà; niente oggetti enormi passati "per comodità".
- Elenchi con `key` stabile e unica, mai l'indice se l'ordine può cambiare.
- Usa i componenti e i token del design system; niente stili fissi per colori e spaziature.

## Stato

- `useState` per lo stato locale; `useReducer` se le transizioni sono molte.
- Stato condiviso con il contesto o con la libreria scelta dal progetto, solo se serve davvero.
- Non derivare in uno stato ciò che si calcola dalle proprietà o da altro stato.
- Dipendenze degli Hook (`useEffect`, `useMemo`, `useCallback`) complete e corrette. `useMemo` e `useCallback` solo dopo aver misurato un problema.

## Dati dal server

- Un solo strato per le chiamate (funzioni dedicate o una libreria di dati del progetto, per esempio TanStack Query).
- Ogni vista gestisce caricamento, errore con "Riprova" e stato vuoto.
- Annulla o ignora le risposte arrivate dopo che il componente è stato rimosso.

## Accessibilità

- Elementi semantici (`button`, `a`, `label`, `nav`) prima di `div` con `onClick`.
- `label` associata a ogni campo (`htmlFor`/`id`).
- Focus gestito nei dialoghi e nei menu; chiusura con il tasto Esc.
- Test con selettori per ruolo e per etichetta (React Testing Library: `getByRole`, `getByLabelText`).

## Prestazioni

- Caricamento su richiesta delle rotte e dei componenti pesanti (`lazy` e `Suspense`).
- Evita di importare librerie intere per una funzione sola.

## Test

- Il framework di test del progetto (per esempio Vitest o Jest con React Testing Library); nome del test con l'ID del requisito.
- Si prova il comportamento visibile all'utente, non i dettagli interni del componente.

## Controlli

Il livello 1 usa di norma `prettier` ed `eslint`; il livello 2 esegue i test. Dopo le modifiche che aggiungono dipendenze o rotte controlla la dimensione dei bundle. Se uno strumento non è installato, dichiaralo nel report.
