# iOS

Da leggere solo se il progetto ha un'app iOS nativa o codice nativo iOS. Prima di usarlo controlla `project.yaml` e il brief delle buone pratiche della wave: se dicono altro, vincono loro.

## Ciclo di vita

- In SwiftUI osserva `scenePhase`: salva a `.background`. Non contare su `applicationWillTerminate`: per un'app che va in secondo piano di norma non arriva.
- Lo stato della schermata da ripristinare sta in `@SceneStorage`; i dati veri nel database.
- Il caricamento parte da `.task { }`, che si annulla quando la vista scompare. Un `Task { }` dentro `onAppear` continua anche dopo.

Sbagliato: `.onAppear { Task { await modello.carica() } }`

Giusto: `.task { await modello.carica() }`

- `CancellationError` non è un errore da mostrare all'utente.

## Concorrenza e memoria

- Lo stato dell'interfaccia sta su `@MainActor`; il lavoro pesante fuori.
- Una closure conservata (timer, osservatore, callback) cattura `[weak self]`; altrimenti la schermata non si libera.
- Niente `!` su dati che arrivano da rete, disco o utente.

## Lavoro in secondo piano

- Pochi secondi per finire una scrittura: `beginBackgroundTask`, chiamato prima di iniziare il lavoro e chiuso sempre con `endBackgroundTask`, anche nel gestore di scadenza: altrimenti il sistema chiude l'app.
- Aggiornamenti periodici: `BGTaskScheduler`, con gli identificativi in `BGTaskSchedulerPermittedIdentifiers` e i gestori registrati una sola volta, prima della fine dell'avvio. Il sistema decide quando eseguirli: l'app deve funzionare anche se non succede.
- Trasferimenti lunghi: `URLSession` con configurazione `background`, ricreata a ogni avvio con lo stesso identificativo. Gli invii partono solo da un file.

## Permessi

- Ogni permesso ha la sua descrizione in `Info.plist` (`NSCameraUsageDescription` e simili): senza, la richiesta fallisce, l'app può chiudersi e la revisione la respinge. Il testo dice a che cosa serve, non "serve la fotocamera".
- Foto: `PhotosPicker` dà all'app solo gli elementi scelti dall'utente. Posizione: comincia da `requestWhenInUseAuthorization`.

## Archiviazione sicura

- Token nel Keychain, mai in `UserDefaults`.
- Accessibilità: `kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly` se serve in secondo piano, altrimenti `kSecAttrAccessibleWhenUnlockedThisDeviceOnly`. La parte `ThisDeviceOnly` lo tiene fuori dal ripristino su altri dispositivi.
- I dati del Keychain possono restare dopo la disinstallazione, senza garanzia: al primo avvio cancella quelli vecchi e non contarci per conservare qualcosa.
- File sensibili con `.completeFileProtection` (illeggibili a dispositivo bloccato: per quelli usati in secondo piano `.completeFileProtectionUnlessOpen`) ed esclusi dal backup (`isExcludedFromBackup`). Alcune operazioni sui documenti dell'utente azzerano l'esclusione: reimpostala dopo ogni salvataggio.
- Non spegnere la protezione delle connessioni con `NSAllowsArbitraryLoads`.

## Store

- Il manifesto della privacy `PrivacyInfo.xcprivacy` dichiara dati raccolti e motivo d'uso delle API che lo richiedono, `UserDefaults` compresa. Aggiornalo se il task ne aggiunge una.
- Tracciare l'utente tra app diverse richiede il consenso di App Tracking Transparency.

## Accessibilità

Testi con stili dinamici (`.font(.body)`), non dimensioni fisse; `accessibilityLabel` sulle icone; aree toccabili di almeno 44x44 punti.

## Controlli

```
xcodebuild test -scheme <Schema> -destination 'platform=iOS Simulator,name=<Dispositivo>'
xcodebuild build -scheme <Schema> -destination 'generic/platform=iOS' CODE_SIGNING_ALLOWED=NO
```

`xcodebuild -list` mostra gli schemi, `xcrun simctl list devices available` i dispositivi. Il simulatore non riproduce i limiti del secondo piano: scrivi nel report che cosa resta da provare su un dispositivo vero.
