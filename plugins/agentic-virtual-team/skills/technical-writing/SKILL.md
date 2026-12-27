---
name: technical-writing
description: End-user documentation method for the Agentic Virtual Team - tutorials, how-to guides, reference and explanations kept apart, manual structure, plain language, numbered steps verified on the running application, screenshots, user-facing release notes, link checks and coverage of every visible feature.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# technical-writing

## Quando usare questa skill

Nella fase `accettazione`, a ogni rilascio e quando nasce una funzione visibile all'utente. La precarica `TechnicalWriter`. Scrivi solo in `docs/utente/`. L'impaginazione con il brand non è tua: la fa `DocumentStudio`.

## 1. Quattro tipi di pagina, mai mescolati

| Tipo | Domanda del lettore | Forma |
|---|---|---|
| tutorial | "sono nuovo, da dove comincio?" | un percorso solo, dall'inizio a un risultato visibile, senza alternative |
| guida pratica | "come faccio X?" | passi numerati per un compito; il titolo è il compito |
| riferimento | "che cosa fa questo campo?" | tabella completa, ordinata come lo schermo |
| spiegazione | "perché funziona così?" | prosa breve, senza passi |

Il segno che una pagina ne mescola due: i passi si interrompono per una spiegazione di più di due frasi. Spostala e collegala.

## 2. Struttura del manuale

1. `introduzione.md`: a che cosa serve, per chi, che cosa non fa.
2. `primi-passi.md`: dall'accesso al primo risultato, in meno di dieci minuti.
3. `guide/<compito>.md`: una per attività.
4. `riferimento.md`: funzioni, campi, ruoli, limiti.
5. `domande-frequenti.md`: solo domande fatte davvero (le dà `SupportTriage`).
6. `problemi.md`: messaggio esatto → causa → che cosa fare.

Per un prodotto con meno di cinque funzioni visibili basta una pagina sola con questi titoli. Crea solo le pagine che hanno contenuto: una vuota è peggio di una assente.

## 3. Linguaggio

- Il titolo dice il compito: "Esportare gli ordini", non "Modulo di esportazione".
- Un passo = un'azione, all'imperativo, con il nome esatto del comando in grassetto. Dopo i passi che cambiano qualcosa, che cosa si vede.
- Le parole sono quelle dello schermo e del `Glossario` dei requisiti. Una cosa, un nome.
- Niente "semplicemente", "basta", "ovviamente". Niente nomi interni: servizi, tabelle, ID.
- Scrivi le condizioni prima del passo: "Serve il ruolo amministratore".
- Avvisa **prima** del passo che non si può annullare, non dopo.

Sbagliato: "Il sistema consente l'esportazione dei dati tramite l'apposita funzionalità".

Giusto:

```markdown
# Esportare gli ordini
<!-- REQ-0012 -->

Serve il ruolo amministratore.

1. Apri **Ordini** e scegli il periodo.
2. Premi **Esporta**. Il browser scarica `ordini.csv`.

Se nel periodo non ci sono ordini, il file contiene solo le intestazioni.
```

## 4. Passi verificati

Un passo si scrive dopo averlo eseguito sull'applicazione, non leggendo il codice o il requisito. Usa sviluppo o staging con dati di prova, mai la produzione.

- Segui la pagina alla lettera, come chi non conosce il prodotto. Se ti serve un passo non scritto, manca.
- Annota nel report versione, ambiente e pagine provate. Una pagina non provata comincia con `> Passi non ancora verificati` e il report la elenca.
- Se l'applicazione fa altro rispetto al requisito, non documentare il difetto come se fosse voluto: segnalalo.

**Screenshot**: solo dove il testo non basta a trovare un comando. Chiedili tramite il manager (Playwright MCP); se manca e Playwright è già nel progetto:

```
npx --no-install playwright screenshot <indirizzo di staging> docs/utente/img/<nome>.png
```

Dati finti nell'immagine, testo alternativo che dice che cosa si deve vedere, nome del file senza spazi. Guarda sempre l'immagine: una pagina di errore produce uno screenshot valido.

## 5. Collegare le pagine ai requisiti

Sotto il titolo della sezione che spiega una funzione metti `<!-- REQ-nnnn -->`: il lettore non lo vede e `doc-coverage.py` lo trova. Più requisiti nello stesso commento sono ammessi, ma solo se la sezione li spiega davvero: lo script controlla che la sezione dica qualcosa (testo o comandi, non un segnaposto, un'immagine senza descrizione o «Passi non ancora verificati»), non che sia giusto.

```
python "${CLAUDE_PLUGIN_ROOT}/skills/technical-writing/scripts/doc-coverage.py" --root "${CLAUDE_PROJECT_DIR}" --requirements .team-memory/progetto/requisiti/requisiti.md --docs docs/utente
```

- Contano i requisiti attivi con `Interfaccia: UI`, tranne quelli con priorità `Won't`.
- `INTERFACE_NOT_DECLARED`: il requisito non dice se si vede. Non deciderlo tu: chiedi a `ProductLead` di completarlo.
- `UNDEFINED_ID`: la pagina cita un requisito tolto. Di solito descrive una funzione che non c'è più.

## 6. Collegamenti e forma

```
python "${CLAUDE_PLUGIN_ROOT}/skills/technical-writing/scripts/docs-lint.py" --root "${CLAUDE_PROJECT_DIR}" --path docs/utente
```

- Collegamenti relativi alla pagina, con `/` e le maiuscole esatte: su Windows un nome sbagliato si apre lo stesso, sul server no.
- Le ancore seguono le regole di GitHub: minuscole, spazi in trattini, punteggiatura tolta, accenti conservati. Un'ancora giusta tranne le maiuscole è un avviso (`ANCHOR_CASE`): correggila. Se il sito usa altre regole, metti un'ancora esplicita `<a id="nome"></a>`.
- Si controllano anche `<a>`, `<img>` (con `srcset`), `<video>` e `<source>`. Ciò che sta nel codice o in `<pre>` non è un collegamento, e in un blocco HTML il Markdown non vale fino alla prima riga vuota, come su GitHub.
- Un percorso con uno spazio non diventa un collegamento: scrivi `%20` o racchiudilo tra `<` e `>`.
- Un collegamento che esce dalla radice, usa `file:` o passa da un collegamento del disco è un errore.
- `a[0](x)` scritto nel testo è davvero un collegamento: metti il codice tra apici inversi. Un indirizzo scritto senza `<` e `>` non si conta tra gli esterni.
- **I collegamenti esterni non si aprono** (`EXTERNAL_LINKS_NOT_CHECKED`): aprili tu o dichiara che non sono stati provati.
- markdownlint gira con regole fisse (niente limite di lunghezza delle righe); la configurazione del progetto e i commenti `markdownlint-disable` non si usano. Se non è installato l'esito è `not_run` anche con i collegamenti a posto: dichiaralo.

## 7. Note di rilascio per l'utente

`docs/utente/novita.md`, la versione più recente in alto. Tre titoli: **Novità**, **Migliorato**, **Corretto**.

- Parti dai requisiti e dai bug chiusi, non dai commit. Se l'utente non può notarlo, non c'è.
- Giusto: "Ora puoi esportare gli ordini in CSV". Sbagliato: "Refactoring di OrderExportService".
- Se deve fare qualcosa (accedere di nuovo, aggiornare), è la prima riga.
- Un problema di sicurezza corretto si descrive solo con il testo approvato da `SecurityEngineer`.

## Script

| Comando | Cosa fa | Codici |
|---|---|---|
| `docs-lint.py --path C` | collegamenti, immagini, ancore; poi `markdownlint-cli2` | `BROKEN_LINK`, `LINT_ERROR`, `PARSE_ERROR` (blocco o commento non chiuso), `PATH_NOT_FOUND`, `INPUT_OUTSIDE_ROOT` (`fail`); `TOOL_ERROR`, `TOOL_TIMEOUT` (`error`); avvisi con `not_run`: `TOOL_NOT_INSTALLED`, `ANCHOR_NOT_CHECKED`, `FILE_SKIPPED`, `NO_FILES`, `WALK_TRUNCATED`; `EXTERNAL_LINKS_NOT_CHECKED`, `ANCHOR_CASE` (avvisi) |
| `doc-coverage.py --requirements R --docs C` | requisiti visibili senza una sezione scritta | `FEATURE_UNDOCUMENTED` (`fail`); avvisi con `not_run`: `INTERFACE_NOT_DECLARED`, `NO_REQUIREMENTS`, `NO_FILES`, `FILE_SKIPPED`; `UNDEFINED_ID` (avviso); `REQUIREMENTS_NOT_FOUND` (`fail`) |

Si leggono solo `.md` e `.markdown`; HTML, reStructuredText, AsciiDoc e MDX sono `FILE_SKIPPED`. `tools.markdownlint-cli2` in `project.yaml` può indicare un altro percorso del programma, senza opzioni. Se uno script manca o dà `not_run`, dichiaralo nel report: non è un successo.
