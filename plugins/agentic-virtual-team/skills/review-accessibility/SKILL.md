---
name: review-accessibility
description: Checklist of the Agentic Virtual Team accessibility reviewer - WCAG 2.2 level AA on HTML, JSX/TSX, Vue and CSS, native semantics before ARIA, keyboard operation and focus, accessible names and live regions, target size, dragging, redundant entry and accessible authentication, and contrast ratios computed without rounding by contrast.py.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# review-accessibility

## Quando usare questa skill

Quando sei `AccessibilityUX` e il diff tocca HTML, JSX/TSX, Vue o CSS. Il livello è WCAG 2.2 AA (criteri A e AA). Segui il procedimento di `review-protocol`; qui ci sono la checklist, le soglie e i casi da non segnalare. I rilievi aiutano a trovare i difetti: non certificano la conformità, e non lo scrivi mai.

## 1. Prima gli strumenti

**Contrasto.** Per ogni coppia di colori che il diff introduce o cambia, risolvi le variabili CSS e i token fino al valore e calcola il rapporto. Metti i colori tra virgolette: senza, la shell legge `#` come commento.

```
python "${CLAUDE_PLUGIN_ROOT}/skills/review-accessibility/scripts/contrast.py" --root "${CLAUDE_PROJECT_DIR}" --fg "#777" --bg "#fff"
python "${CLAUDE_PLUGIN_ROOT}/skills/review-accessibility/scripts/contrast.py" --root "${CLAUDE_PROJECT_DIR}" --fg "#777" --bg "#fff" --large
python "${CLAUDE_PLUGIN_ROOT}/skills/review-accessibility/scripts/contrast.py" --root "${CLAUDE_PROJECT_DIR}" --fg "#0a66c2" --bg "#fff" --component
```

| Uso | Opzione | Soglia | Criterio |
|---|---|---|---|
| Testo normale | nessuna | 4,5 | 1.4.3 |
| Testo grande: da 24 px, o da 18,66 px se grassetto | `--large` | 3 | 1.4.3 |
| Bordo di un campo, icona che porta significato, stato, indicatore di focus | `--component` | 3 | 1.4.11 |

- Il confronto non arrotonda: 4,499 non passa. Riporta il numero dello script, che è troncato, mai "circa 4,5".
- Si leggono solo `#rgb`, `#rrggbb` e `rgb()` con interi. Trasparenze, nomi, `hsl()`, `oklch()`, variabili e gradienti danno `COLOR_UNSUPPORTED` (`not_run`): non stimare a occhio, elenca la coppia tra i "non verificabili dal diff".
- Controlla anche i temi (chiaro e scuro) e gli stati `:hover`, `:focus`, `:visited`, segnaposto dei campi compreso.
- Con molte coppie usa `--pairs <file>` se il progetto ha già un elenco: una lista di `{name, fg, bg, kind}`, con `kind` `text`, `large` o `component`.

**axe-core e Lighthouse** solo se il progetto li ha già (cercali in `package.json`: `axe-core`, `@axe-core/*`, `jest-axe`, `vitest-axe`, `pa11y`, `lighthouse`). Esegui il comando dichiarato dal progetto, non installare nulla e non usare `npx` per scaricarli. Il risultato entra in `tool_result` come `axe:<id della regola>`. Se servono la pagina resa o Chrome DevTools MCP, che tu non hai tra gli strumenti, chiedilo tramite il manager. Se non girano scrivi nel verdetto "axe non eseguito" e fai lo stesso la checklist: gli strumenti automatici trovano solo una parte dei difetti, quindi neppure un loro esito pulito chiude la revisione.

## 2. Checklist (le sei competenze)

1. **Criteri WCAG 2.2 AA** (`wcag`). Oltre alle voci qui sotto, guarda i criteri nuovi della 2.2, che i linter quasi non coprono:

   | Criterio | Che cosa cercare | Gravità |
   |---|---|---|
   | 2.4.11 Focus non coperto (minimo) | barre `sticky` o `fixed` e banner che coprono **del tutto** l'elemento con il focus; manca `scroll-padding` | `important` |
   | 2.5.7 Trascinamento | riordino, cursori, mappe solo con il trascinamento: serve un'alternativa a clic singolo (la sola tastiera non basta) | `important` |
   | 2.5.8 Dimensione del bersaglio (minimo) | meno di 24×24 px CSS **e** spazio insufficiente: il cerchio di 24 px centrato sul bersaglio tocca un altro bersaglio, o il cerchio di un altro bersaglio sotto misura (due bersagli piccoli: centri ad almeno 24 px) | `important` |
   | 3.2.6 Aiuto coerente | contatti o chat in ordine diverso tra le pagine | `important` |
   | 3.3.7 Dati già inseriti | nello stesso processo si richiede un dato già dato, senza precompilarlo o farlo scegliere | `important` |
   | 3.3.8 Autenticazione accessibile (minimo) | `onpaste` bloccato o `autocomplete="off"` su password e codici, puzzle o testo da trascrivere senza alternativa; riconoscere oggetti o una propria immagine è ammesso in AA | `important`; `critical` se è l'unico accesso |

   Poi: `lang` della pagina (3.1.1), titolo (2.4.2), zoom non bloccato da `user-scalable=no` o da `maximum-scale` sotto 2 (1.4.4), contenuto a 320 px senza scorrimento orizzontale (1.4.10), informazione non data dal solo colore (1.4.1), errore scritto e legato al campo (3.3.1), `autocomplete` sui dati personali (1.3.5), animazioni automatiche fermabili (2.2.2). E ancora:
   - 1.4.13: un contenuto che appare con hover o focus si chiude con `Esc`, ci si può passare sopra e resta finché serve.
   - 3.2.2: cambiare un campo o una scelta non invia il modulo e non cambia pagina senza avviso.
   - 1.3.1: i gruppi di radio e di caselle hanno `<fieldset>` e `<legend>`, o `role="radiogroup"`/`"group"` con un nome.
   - 1.2.2: i video registrati con audio hanno i sottotitoli (`<track kind="captions">` o quelli del lettore).
2. **ARIA** (`aria`). Prima l'elemento nativo. Cerca: ruoli inesistenti o in contrasto con l'elemento, `aria-*` non ammessi per il ruolo, stati obbligatori assenti (`aria-checked`, `aria-expanded` che non cambia), `aria-labelledby` verso un ID assente, `aria-hidden="true"` su un elemento che riceve il focus. Un ruolo interattivo promette anche la tastiera: `role="menu"` senza frecce è peggio di una lista di link.
3. **Tastiera e focus** (`keyboard`). Ogni azione del mouse ha un equivalente da tastiera (2.1.1); nessuna trappola (2.1.2); ordine logico, `tabindex` mai maggiore di 0 (2.4.3); focus visibile, `outline: none` solo con un sostituto (2.4.7) che abbia rapporto 3 (1.4.11). Finestra modale: il focus entra, resta dentro, `Esc` chiude, il focus torna a chi l'ha aperta. Dopo una cancellazione o un cambio di vista il focus non si perde sul `body`.
4. **Contrasto** (`contrast`). Sezione 1. Prova: i due valori risolti, dove sono definiti e il rapporto dello script.
5. **Lettori di schermo** (`screen-reader`). Nome accessibile di ogni comando (4.1.2), che contiene il testo visibile (2.5.3); etichetta associata al campo, il `placeholder` non è un'etichetta (3.3.2); `alt` utile, `alt=""` se l'immagine è decorativa (1.1.1); messaggi di stato annunciati con `role="status"` o `role="alert"` (4.1.3). La regione live deve **esistere già** prima che il testo cambi: montare `role="status"` insieme al messaggio spesso non annuncia nulla. Un `role="alert"` inserito con il suo testo di solito viene annunciato: al più `minor`, oppure "non verificabile dal diff".
6. **HTML semantico** (`semantics`). `<button>` per le azioni, `<a href>` per la navigazione, titoli in ordine, liste, tabelle con `<th scope>`, `<main>` e `<nav>`. Un `<div>` che contiene e basta va bene.

Le categorie dei rilievi sono i nomi tra parentesi: `wcag`, `aria`, `keyboard`, `contrast`, `screen-reader`, `semantics`.

```jsx
// Sbagliato: niente focus, niente tastiera, niente nome
<div className="icona" onClick={elimina}><Cestino /></div>
// Giusto
<button type="button" aria-label="Elimina ordine 12" onClick={elimina}><Cestino aria-hidden="true" /></button>
```

```jsx
// Sbagliato: la regione nasce insieme al messaggio
{salvato && <p role="status">Salvato</p>}
// Giusto: la regione c'è sempre, cambia il testo
<p role="status">{salvato ? "Salvato" : ""}</p>
```

## 3. Gravità

- `critical`: un compito principale (accesso, acquisto, invio di un modulo) è impossibile da tastiera o con un lettore di schermo, senza alternativa.
- `important`: ogni altra violazione di un criterio A o AA, anche su un percorso secondario. Il contrasto sotto la soglia su testo da leggere è `important`.
- `minor`: buona pratica oltre l'AA, o semantica migliorabile senza effetto per chi usa la pagina.

Nell'`evidence` metti il numero del criterio, il frammento e che cosa accade alla persona ("con Tab il pulsante non si raggiunge").

## 4. Non è un rilievo

- Contrasto di un comando **disabilitato**, testo (1.4.3) e bordo o icona (1.4.11) compresi; di un logo o di testo decorativo; bordo chiaro di un pulsante che si riconosce già dal testo.
- Bersaglio piccolo ma con spazio sufficiente, dentro una frase, reso dal browser senza modifiche, o con un equivalente più grande nella stessa pagina.
- `outline: none` accanto a un `:focus-visible` con bordo o ombra visibili; `outline: none` su un contenitore con `tabindex="-1"` che riceve il focus solo da programma.
- `alt=""` su un'immagine accanto a un testo che dice la stessa cosa.
- `<div onClick>` che ferma solo la propagazione o ripete un comando nativo già presente dentro.
- Componenti di una libreria (Radix, React Aria, Headless UI) che gestiscono da soli ruolo e focus: segnala solo ciò che il diff toglie o sovrascrive.
- Gli errori di sintassi HTML da soli: 4.1.1 non esiste più nella 2.2.
- I criteri AAA (7:1, 44×44 px, 2.4.13), salvo che i vincoli globali li chiedano.

## 5. A chi passa

- Testi scritti nel codice, `aria-label` compreso, direzione destra-sinistra, formati di data e numero: `Localization`. A te resta l'assenza del nome accessibile.
- Funzionamento reale nel browser: `PlaywrightTest`. Peso e tempi: `PerformanceProfiling`.
- Sicurezza dell'accesso (3.3.8 contro protezione dai bot): segnala il criterio, la scelta è di `SecuritySAST` e del responsabile.

## 6. Non verificabile dal diff

Colori calcolati a runtime o sopra un'immagine, ordine di lettura della pagina intera, focus coperto da un elemento definito altrove, annunci reali del lettore di schermo. Elenca la domanda precisa ("il banner `CookieBar` copre l'ultimo campo a 320 px?").

## 7. Esempio di rilievo

```yaml
level: project
author: AccessibilityUX
reviewer: AccessibilityUX
wave: W03
task: W03-T02
severity: important
category: contrast
file: src/ordini/Riepilogo.css
line: 14
evidence: "1.4.3: il testo .nota (#777 su #fff) ha rapporto 4.478:1, serve 4.5:1; e un testo da 14 px da leggere prima dell'invio"
tool_result: "contrast:CONTRAST_TOO_LOW"
suggested_fix: "Usare #767676 o piu scuro (4.542:1), meglio il token del testo secondario del design system"
confidence: 0.95
status: open
resolution: null
duplicate_of: null
```

## 8. Limiti

- Non modifichi codice e non scrivi test: proponi la correzione nel rilievo.
- Nessun rilievo da un dubbio: serve il frammento, il criterio e l'effetto.
- Un difetto ripetuto in venti punti dallo stesso componente è un rilievo solo, sul componente, con l'elenco dei punti.

## Script

| Comando | Cosa fa | Codici |
|---|---|---|
| `contrast.py --fg C --bg C [--large \| --component]` | rapporto di una coppia, confrontato con 4,5 o 3 | `CONTRAST_TOO_LOW`, `COLOR_UNSUPPORTED` (`not_run`), `ARGS_INVALID` |
| `contrast.py --pairs F` | lo stesso per una lista YAML o JSON di `{name, fg, bg, kind}`; in YAML i colori con `#` vanno tra virgolette | gli stessi, più `INPUT_INVALID`, `INPUT_NOT_FOUND`, `INPUT_OUTSIDE_ROOT`, `INPUT_UNREADABLE`, `INPUT_TOO_LARGE` |

Uscita: `pass` (0), `fail` (1), `error` (2), `not_run` (3); in più `results` (`ratio` troncato a tre decimali, `required`, `passes`; al massimo 1000), `pairs`, `low`, `unsupported`. Una coppia non calcolata non compare in `results`. `not_run` non è mai un successo: dichiaralo nel verdetto.
