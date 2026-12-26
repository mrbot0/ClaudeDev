# Android

Da leggere solo se il progetto ha un'app Android nativa o codice nativo Android. Prima di usarlo controlla `project.yaml` e il brief delle buone pratiche della wave: se dicono altro, vincono loro.

## Ciclo di vita

- `ViewModel` sopravvive alla rotazione, non alla chiusura del processo: per quella `SavedStateHandle` o `rememberSaveable`, con pochi dati piccoli (un ID, non un elenco).
- Un `ViewModel` non conserva `Activity`, `View` o `Context` di una schermata.
- In Compose raccogli i flussi con `collectAsStateWithLifecycle()`: `collectAsState()` continua anche in secondo piano. Con le `View` usa `repeatOnLifecycle(Lifecycle.State.STARTED)`.

Sbagliato: `lifecycleScope.launch { vm.stato.collect { mostra(it) } }`

Giusto:

```kotlin
lifecycleScope.launch {
    repeatOnLifecycle(Lifecycle.State.STARTED) { vm.stato.collect { mostra(it) } }
}
```

## Coroutine

- Mai `GlobalScope`. Rete e disco fuori dal thread principale: la funzione `suspend` sceglie da sola il suo `Dispatchers.IO`.
- `catch (e: Exception)` cattura anche `CancellationException`: rilanciala, altrimenti l'annullamento si perde.

## Dati e lavoro in secondo piano

- Room è la fonte dell'interfaccia. Ogni cambio di schema ha una `Migration` provata con `MigrationTestHelper`. `fallbackToDestructiveMigration` cancella i dati dell'utente, coda offline compresa.
- Lavoro da finire anche ad app chiusa: `WorkManager` con `enqueueUniqueWork` e vincolo di rete. Un `Worker` può ripartire da capo: rendilo idempotente.
- Un servizio in primo piano richiede una notifica e, se l'app punta ad Android 14 o successivi, il tipo dichiarato nel manifest e il permesso di quel tipo (`FOREGROUND_SERVICE_CAMERA` e simili): solo per lavori che l'utente vede in corso.

## Permessi

- Chiedili con `ActivityResultContracts.RequestPermission`. Le notifiche richiedono `POST_NOTIFICATIONS` da Android 13.
- Foto: il selettore di sistema (`PickVisualMedia`) non richiede permessi.
- Controlla il manifest unito dopo aver aggiunto una libreria: può portare permessi suoi.

## Archiviazione sicura

- Chiavi in Android Keystore. `EncryptedSharedPreferences` è deprecata, come tutta `security-crypto` dalla 1.1.0: non usarla in codice nuovo. Cifra con una chiave AES-GCM del Keystore e salva il testo cifrato in DataStore.
- Escludi dal backup i file con token o dati cifrati (`dataExtractionRules`, e `fullBackupContent` per le versioni precedenti ad Android 12): ripristinati su un altro dispositivo non si decifrano. In `dataExtractionRules` escludili sia da `cloud-backup` sia da `device-transfer`: una sezione che manca copia tutto.
- `android:exported="false"` per ogni componente che non serve ad altre app. I dati di un `Intent` esterno sono non fidati.

## Accessibilità

`contentDescription` sulle icone che hanno un'azione, `null` su quelle decorative; testi in `sp`; aree toccabili di almeno 48x48 dp.

## Controlli

```
./gradlew testDebugUnitTest lintDebug assembleDebug
./gradlew connectedDebugAndroidTest
```

- Su Windows `gradlew.bat`. Il secondo comando richiede un dispositivo o un emulatore: se manca, dichiaralo.
- Se il task tocca reflection, serializzazione o librerie, costruisci anche la variante con R8 (`./gradlew assembleRelease`): le classi tolte dalla riduzione si vedono solo lì.
- Prova la chiusura del processo: app in secondo piano, `adb shell am kill <pacchetto>`, poi riaprila dalle recenti.
