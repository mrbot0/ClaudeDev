# Flutter

Da leggere solo se il progetto usa Flutter. Prima di usarlo controlla `project.yaml` e il brief delle buone pratiche della wave: se dicono altro, vincono loro. Per il codice nativo leggi anche `ios.md` o `android.md`.

## Ciclo di vita

- Dopo ogni `await` il widget può non esserci più.

Sbagliato:

```dart
await salva();
Navigator.of(context).pop();
```

Giusto:

```dart
await salva();
if (!context.mounted) return;
Navigator.of(context).pop();
```

- Dentro uno `State`, prima di `setState` controlla `mounted`.
- In `dispose` chiudi ciò che hai creato: `TextEditingController`, `AnimationController`, `FocusNode`, `StreamSubscription`, `Timer`.
- Per il passaggio in secondo piano usa `AppLifecycleListener`. Lo stato da ripristinare dopo la chiusura del processo richiede `RestorationMixin` o un salvataggio tuo.

## Widget

- `build` non ha effetti: niente chiamate di rete né scritture. Può girare a ogni fotogramma.

Sbagliato: `FutureBuilder(future: api.carica(), ...)`. Ogni ricostruzione rifà la chiamata.

Giusto: crea il `Future` in `initState`, conservalo in un campo e passa quello.

- Costruttori `const` dove possibile; elenchi lunghi con `ListView.builder`; `key` stabile sugli elementi che cambiano ordine.
- Dividi in widget, non in metodi che restituiscono widget: solo i primi si ricostruiscono da soli.
- Lavoro pesante (JSON grandi, immagini) in un altro isolate con `Isolate.run`.

## Stato e dati

- Usa la soluzione di stato del progetto (Riverpod, Bloc, Provider): non aggiungerne una seconda.
- Caricamento, errore e dati sono casi di una `sealed class`: lo `switch` senza un caso non compila.
- Database locale (`drift`, `sqflite`): ogni cambio di schema aumenta la versione e ha la sua migrazione, provata partendo dalla versione precedente con dati dentro.

## Archiviazione e segreti

- Token con `flutter_secure_storage`, mai in `shared_preferences`. Su Android escludi i suoi file dal backup automatico: dopo un ripristino la chiave non c'è più e la lettura dà errore.
- Nessun segreto nell'app: `--dart-define` lascia il valore nel pacchetto e `--obfuscate` cambia solo i nomi, non cifra.

## Codice nativo

- Un canale (`MethodChannel`) può dare `PlatformException` e `MissingPluginException`: gestiscile.
- Dopo una modifica nativa o un plugin nuovo serve riavviare l'app: il ricaricamento a caldo non basta.
- I permessi si dichiarano in entrambi i progetti, `Info.plist` e `AndroidManifest.xml`.

## Accessibilità

`Semantics` o `tooltip` sulle icone; il layout regge il testo ingrandito dall'utente: niente altezze fisse attorno al testo.

## Controlli

```
dart format --output=none --set-exit-if-changed .
flutter analyze
flutter test
flutter build apk --debug
flutter build ios --no-codesign
```

L'ultimo comando richiede macOS con Xcode. Il progetto può avere codice generato: se cambi le annotazioni rilancia `dart run build_runner build`. Prestazioni solo in modalità profilo (`flutter run --profile`), su un dispositivo vero: in debug i tempi non valgono.
