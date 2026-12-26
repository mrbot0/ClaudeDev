# React Native

Da leggere solo se il progetto usa React Native, con o senza Expo. Prima di usarlo controlla `project.yaml` e il brief delle buone pratiche della wave: se dicono altro, vincono loro. Per il codice nativo leggi anche `ios.md` o `android.md`.

## Prima di tutto: Expo o no

Se `package.json` contiene `expo` e le cartelle `ios/` e `android/` non sono nel repository, le genera `npx expo prebuild` da `app.json` o `app.config`: una modifica fatta a mano lì dentro si perde con `npx expo prebuild --clean`. Le modifiche native passano da un config plugin. Le librerie si aggiungono con `npx expo install`, che sceglie la versione compatibile.

## Ciclo di vita

- `AppState` avvisa del passaggio in secondo piano. Togli l'ascolto nella pulizia dell'effetto.

```tsx
useEffect(() => {
  const ascolto = AppState.addEventListener("change", (stato) => {
    if (stato === "background") salvaBozza();
  });
  return () => ascolto.remove();
}, [salvaBozza]);
```

- Con React Navigation una schermata coperta resta montata: gli effetti continuano. Per ciò che vale solo a schermata visibile usa `useFocusEffect`.
- Annulla le richieste con `AbortController` nella pulizia dell'effetto.

## Elenchi e prestazioni

Sbagliato: `<ScrollView>{ordini.map(o => <Riga key={o.id} {...o} />)}</ScrollView>`. Costruisce subito tutte le righe.

Giusto: `<FlatList data={ordini} keyExtractor={o => o.id} renderItem={renderRiga} />`, con `renderRiga` stabile e `Riga` in `memo`.

- Le animazioni girano sul thread dell'interfaccia: `useNativeDriver: true` o Reanimated.
- Misura in una build di rilascio: in sviluppo i tempi non valgono.

## Errori tipici

- `{conteggio && <Testo />}` con `conteggio` a 0 prova a mostrare `0` fuori da `<Text>` e l'app si interrompe: scrivi `{conteggio > 0 && ...}`.
- Il testo sta sempre dentro `<Text>`.
- Differenze tra piattaforme con `Platform.select` o file `.ios.tsx` e `.android.tsx`, non con condizioni sparse.
- Gestisci il tasto Indietro di Android e la tastiera che copre i campi.

## Archiviazione e segreti

- Token con `expo-secure-store` o `react-native-keychain`. `AsyncStorage` non è cifrato.
- `expo-secure-store` si esclude da solo dal backup di Android; se il progetto ha regole di backup proprie, escludi tu `SecureStore`. Su iOS i dati possono restare dopo la disinstallazione, senza garanzia.
- Le variabili `EXPO_PUBLIC_*`, e in generale ogni valore usato dal JavaScript, finiscono nel pacchetto: mai segreti.
- I parametri di un collegamento profondo sono dati non fidati: validali prima di navigare. Non mettere mai token in un collegamento: un'altra app può registrare lo stesso schema. Per l'accesso usa OAuth con PKCE.

## Aggiornamenti senza store

Un aggiornamento del solo JavaScript (EAS Update e simili) non può contenere codice nativo nuovo. Se il task aggiunge o aggiorna un modulo nativo serve una build nuova con una `runtimeVersion` diversa: altrimenti l'aggiornamento arriva ad app che non hanno quel codice e può interromperle. La politica `fingerprint` cambia la versione da sola quando cambia la parte nativa.

## Accessibilità

`accessibilityRole` e `accessibilityLabel` sui comandi; `hitSlop` per le icone piccole; prova con il testo ingrandito dal sistema.

## Controlli

- `npx tsc --noEmit`, ESLint e i test del progetto (Jest con React Native Testing Library, selettori per ruolo ed etichetta).
- Con Expo: `npx expo-doctor`, poi `npx expo export` per verificare che il pacchetto JavaScript si costruisca.
- Con Expo le cartelle `android/` e `ios/` possono mancare: prima `npx expo prebuild`, che modifica anche `package.json`. Se nel repository non c'erano, non aggiungerle.
- Android: `./gradlew assembleDebug` dentro `android/`. iOS, solo su macOS: `pod install` dentro `ios/`, poi `xcodebuild` come in `ios.md`.
- I test in Jest simulano i moduli nativi: non dimostrano che la parte nativa funzioni. Dichiara nel report che cosa hai provato su dispositivo o emulatore.
