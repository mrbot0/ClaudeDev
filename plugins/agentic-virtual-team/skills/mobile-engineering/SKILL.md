---
name: mobile-engineering
description: Mobile method for Agentic Virtual Team developers - app lifecycle, offline work and synchronization, permissions asked only when needed, notifications, secure storage and store publishing - with per-platform references loaded only for the stack in use and the build commands for each platform.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# mobile-engineering

## Quando usare questa skill

Quando implementi un task di un'app iOS, Android o multipiattaforma. La precarica `MobileEngineer`. Il flusso del task (lettura, prenotazione dei file, test, report) è in `dev-tracking`; qui c'è il metodo per l'app.

## Ciclo di vita

Il sistema può chiudere l'app in secondo piano in qualunque momento, senza avvisare.

- Ciò che l'utente ha scritto si salva quando cambia, non alla chiusura.
- Allo stato si torna dopo tre eventi diversi: rotazione o ridimensionamento, ritorno dal secondo piano, processo chiuso dal sistema. Provali tutti e tre.
- Timer, posizione, sensori e connessioni aperte si fermano quando la schermata non è visibile.
- Una risposta che arriva dopo la chiusura della schermata non deve toccarla.
- Un lavoro che deve finire anche ad app chiusa passa dal pianificatore del sistema, che decide quando eseguirlo: non promettere un orario preciso.

## Offline e sincronizzazione

- L'interfaccia legge dal database locale; la rete lo aggiorna. Così la schermata funziona anche senza rete.
- Una modifica offline entra in una coda **su disco**, con un identificativo creato dal dispositivo e inviato al server come chiave di idempotenza: un secondo invio non crea un doppione.
- I nuovi tentativi hanno attese crescenti con una parte casuale e un limite. Un errore 4xx, tranne 408 e 429, non si ripete: si mostra.
- Il conflitto ha una regola scritta nel contratto (versione della riga, vince il server, unione per campo). Mai l'orologio del dispositivo per decidere chi vince.
- L'utente vede che cosa non è ancora sincronizzato.
- Il server riceve versioni vecchie dell'app per mesi: un campo tolto dall'API le rompe. Se il contratto lo prevede è un `BLOCKED`, non un dettaglio.

Sbagliato: inviare la modifica e, se la rete manca, mostrare "riprova".

Giusto: salvare la modifica in locale con stato "da inviare", aggiornare la schermata, inviarla quando torna la rete.

## Permessi

- Si chiedono quando l'utente usa la funzione, mai all'avvio.
- Prima del dialogo del sistema spiega a che cosa serve; dopo un rifiuto definitivo il dialogo non compare più e resta solo il rimando alle impostazioni.
- L'app funziona anche con il permesso negato, revocato o parziale (posizione approssimata, solo alcune foto).
- Se esiste un selettore del sistema (foto, contatti, file) usalo: non richiede permessi.

## Notifiche

- Una notifica può non arrivare, arrivare tardi o due volte. È un avviso: i dati si rileggono dal server.
- Nel testo nessun dato sensibile: compare a schermo bloccato.
- Il token del dispositivo cambia: aggiornalo sul server a ogni variazione e cancellalo all'uscita dall'account.
- L'indirizzo aperto da una notifica o da un collegamento è un dato non fidato: valida rotta e parametri, e l'accesso alla risorsa.

## Archiviazione sicura

- Token e chiavi solo nell'archivio protetto del sistema (Keychain, Keystore). Mai in preferenze, file o log.
- Dati offline sensibili cifrati, con la chiave nell'archivio protetto, ed esclusi dai backup.
- Un segreto dentro l'app si estrae dal pacchetto: le chiavi dei servizi stanno sul server.
- All'uscita dall'account si cancellano token, database locale, cache e coda.

## Pubblicazione negli store

- Il numero di build cresce a ogni invio. Le chiavi di firma non stanno nel repository.
- La dichiarazione sui dati raccolti deve corrispondere al codice, librerie comprese: se il task aggiunge una raccolta di dati, un permesso o una libreria, scrivilo nel report.
- Una versione pubblicata non si richiama: funzioni rischiose dietro un interruttore remoto, rilascio graduale.
- Tu produci la build e la verifichi. Firma di distribuzione e invio allo store spettano al rilascio, con approvazione.

## Riferimenti per piattaforma

Carica solo il riferimento dello stack in uso, indicato da `project.yaml` o dal brief.

- iOS (Swift): `references/ios.md`
- Android (Kotlin): `references/android.md`
- Flutter: `references/flutter.md`
- React Native: `references/react-native.md`

Per Flutter e React Native leggi anche il riferimento della piattaforma se il task tocca codice nativo. Se lo stack non è nell'elenco, dillo nel report e segui i principi di questa skill.

## Controlli deterministici

```
python "${CLAUDE_PLUGIN_ROOT}/skills/deterministic-checks/scripts/run-checks.py" --root "${CLAUDE_PROJECT_DIR}" run --level 2 --files <file1> <file2>
```

| Comando | Cosa fa | Codici |
|---|---|---|
| `run-checks.py run --level 1-2 [--files ...]` | controlli del livello indicato | `CHECK_FAILED`, `TOOL_NOT_INSTALLED`, `NO_CHECKS_CONFIGURED` |

`run-checks.py` ha controlli propri solo per Python, TypeScript e JavaScript. Per Swift, Kotlin e Dart esegui i comandi del riferimento e scrivi nel report comando e risultato.

**Build per piattaforma.** Costruisci ogni piattaforma toccata dal task: una modifica comune in Flutter o React Native le tocca entrambe. La build di iOS richiede macOS con Xcode: se manca, scrivi nel report "build iOS non eseguita". Un controllo non eseguito non è un successo.

## Riferimenti

- `references/ios.md`
- `references/android.md`
- `references/flutter.md`
- `references/react-native.md`
