---
name: requirements-quality
description: Defect taxonomy, severity rules and deterministic checks for Agentic Virtual Team requirements, and how to turn each defect into one clear question for the user.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# requirements-quality

## Quando usare questa skill

Dopo ogni versione del documento dei requisiti, prima del gate dei requisiti (`requirements-gate`) e quando un'altra fase segnala un requisito problematico. La usa `RequirementsQuality`. Trovi i difetti e li trasformi in domande: non correggi mai i requisiti, li riscrive `RequirementsElicitation`.

## Caratteristiche di un buon requisito

Ispirate a ISO/IEC/IEEE 29148. Un requisito è:

- **necessario**: serve a un obiettivo dell'utente;
- **non ambiguo**: ha una sola lettura;
- **verificabile**: ha un criterio di accettazione (REQ) o una misura e un metodo di verifica (NFR);
- **fattibile**: nei vincoli tecnici e di costo;
- **coerente**: non contraddice altri requisiti né le fonti;
- **tracciabile**: ha un ID e una fonte.

## Procedura

1. Esegui prima gli strumenti deterministici (sezione Script) e raccogli i risultati.
2. Poi analizza il significato: contraddizioni, casi mancanti (errori, permessi, limiti, volumi), requisiti non funzionali dimenticati per le categorie scoperte da `req-coverage.py`, requisiti in contrasto con le fonti del contesto.
3. Valuta ogni requisito. Assegna tipo e gravità a ogni difetto.
4. Per ogni difetto scrivi una domanda (sezione "Formato della domanda").
5. Scrivi il rapporto in `progetto/requisiti/difetti-vN.md` e restituisci l'esito per il gate.

## Tassonomia dei difetti e gravità di default

| Tipo | Esempio | Gravità |
|---|---|---|
| Ambiguo | "il sistema deve essere veloce" | da chiarire (bloccante se NFR) |
| Incompleto | manca il comportamento in caso di errore | bloccante se tocca dati o pagamenti, altrimenti da chiarire |
| Contraddittorio | REQ-0012 e REQ-0019 si escludono | bloccante |
| Non verificabile | nessun criterio di accettazione | bloccante |
| Non fattibile | vincolo tecnico o di costo impossibile | bloccante |
| Duplicato | due requisiti quasi uguali | suggerimento |
| NFR mancante | nessun requisito di sicurezza per dati personali | bloccante se `pii`/`payments`, altrimenti da chiarire |
| Ambito implicito | funzione data per scontata ma non scritta | da chiarire |

Le gravità sono `bloccante`, `da chiarire`, `suggerimento`. Non declassare mai un difetto per far passare il gate.

## Formato della domanda

Una sola domanda per difetto, in tre parti:

1. **Contesto** in una frase: cita il requisito (`REQ-0012`) e il difetto.
2. **Domanda**: una frase, chiusa o con scelta.
3. **Esempio di risposta utile**.

Esempio: "REQ-0012 chiede un'esportazione 'veloce'. Quale tempo massimo è accettabile, con quanti ordini? Esempio: 'fino a 10000 ordini in 30 secondi'."

Ordina le domande per gravità: prima i bloccanti. Il rapporto contiene tutte le domande; l'invio all'utente (raggruppate per tema, al massimo `requirements.max_questions_per_turn`) lo fa la sessione principale tramite il `summary` con stato `NEEDS_CONTEXT`.

Se una risposta dell'utente contraddice un documento che l'utente stesso ha fornito, il difetto è `da chiarire`: la domanda cita entrambe le fonti e non scegli tu.

## Script

I comandi hanno questa forma:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/requirements-quality/scripts/req-lint.py" --root "${CLAUDE_PROJECT_DIR}" <requisiti.md>
```

```
python "${CLAUDE_PLUGIN_ROOT}/skills/requirements-quality/scripts/req-coverage.py" --root "${CLAUDE_PROJECT_DIR}" <requisiti.md> --tags pii,payments
```

```
python "${CLAUDE_PLUGIN_ROOT}/skills/requirements-quality/scripts/req-refs.py" --root "${CLAUDE_PROJECT_DIR}" <requisiti.md>
```

```
python "${CLAUDE_PLUGIN_ROOT}/skills/requirements-quality/scripts/req-dup.py" --root "${CLAUDE_PROJECT_DIR}" <requisiti.md> --threshold 0.8
```

`req-dup.py` confronta due `REQ` (o due `NFR`) non `rimosso` con la somiglianza di Jaccard tra le parole (minuscole, almeno 3 lettere) di titolo + `Descrizione` + criteri (REQ) oppure titolo + `Misura` (NFR); un REQ e un NFR non si confrontano. Le coppie con valore ≥ soglia sono `NEAR_DUPLICATE`, con `where` = `REQ-a,REQ-b`. La soglia è `--threshold` oppure il parametro `requirements.duplicate_threshold` (default `0.80`, ammessi i valori in (0, 1]; fuori è `ARGS_INVALID` per `--threshold` ed `error` `PARAMETER_INVALID` per il parametro configurato). Un ID ripetuto si confronta una volta sola (la ripetizione è `ID_DUPLICATE` di `req-doc.py`). Si elencano al più 100 coppie, più un rilievo «altre N coppie omesse»; l'extra `pairs_total` dà il numero vero (dopo un'importazione con copia e incolla correggi i requisiti e ripeti).

`req-lint.py` controlla i valori dei campi `Descrizione`, `Criteri di accettazione`, `Misura`, `Come si verifica` dei requisiti non `rimosso` e il testo di `Scenari`. Non controlla `Priorità`, `Stato`, i titoli, i commenti HTML, `Glossario`, `Fuori ambito`, `Domande aperte`. Una parola riceve un solo codice (nell'ordine `TBD_FOUND`, `WEAK_VERB`, `AMBIGUOUS_TERM`); le voci del lessico perdono l'annotazione tra parentesi. `NUMBER_WITHOUT_UNIT` vale per `Misura` e per le righe con un confronto (`≤`, `entro`, `almeno`...), esclusi ID, date e percentili (`95°`).

`req-coverage.py` verifica che ogni categoria richiesta abbia almeno un NFR non `rimosso` con quella `Categoria` (maiuscole ininfluenti). Categorie di base sempre richieste: `prestazioni`, `sicurezza`, `disponibilità`, `usabilità`, `manutenibilità`. In più, per tag di `--tags`: `pii` → `privacy`, `conformità`; `payments` → `sicurezza`, `conformità`, `disponibilità`; `security` → `sicurezza`; `hot_path` → `prestazioni`; `ui` → `accessibilità`, `usabilità`; `porting` → `portabilità`. Un tag diverso da questi è `ARGS_INVALID`. Ogni categoria scoperta è un `NFR_CATEGORY_MISSING` con la categoria nel `where`.

`req-refs.py` segnala gli ID `REQ-`/`NFR-` citati nel testo (fuori dai titoli dei requisiti e dai blocchi di codice) che il documento non definisce (`UNDEFINED_ID`; un requisito `rimosso` resta definito) e i termini di dominio scritti in corsivo che non sono nel `Glossario` (`UNDEFINED_TERM`). Convenzione del corsivo: un termine di dominio si scrive `*ordine*` o `_ordine_`, mai in grassetto, senza spazi dentro i delimitatori (`2 * 3 * 4` e `x _ y _ z` non sono corsivi); le etichette in grassetto (`**Attori:**`) non sono termini. Il codice in linea (tra apici inversi, per esempio `*.py` o un ID di esempio) è escluso da entrambi i controlli. I termini si cercano in `Descrizione`, `Criteri di accettazione`, `Misura`, `Come si verifica` e `Scenari`. Il confronto con il glossario ignora maiuscole e spazi multipli.

La validazione del documento (`req-doc.py validate`) è della skill `requirements-elicitation`:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/requirements-elicitation/scripts/req-doc.py" --root "${CLAUDE_PROJECT_DIR}" validate <requisiti.md>
```

| Comando | Cosa fa | Codici |
|---|---|---|
| `req-lint.py <requisiti.md>` | parole ambigue, verbi deboli, segnaposto, numeri senza unità | `TBD_FOUND`, `WEAK_VERB`, `AMBIGUOUS_TERM` (dal lessico calibrato `requirements.ambiguous_lexicon`), `NUMBER_WITHOUT_UNIT` |
| `req-coverage.py <requisiti.md> [--tags pii,payments]` | categorie di NFR non coperte | `NFR_CATEGORY_MISSING` (per categoria) |
| `req-refs.py <requisiti.md>` | riferimenti a ID o termini non definiti | `UNDEFINED_ID`, `UNDEFINED_TERM` (termine non nel glossario) |
| `req-dup.py <requisiti.md> [--threshold X]` | requisiti quasi uguali | `NEAR_DUPLICATE` (coppie) |
| `req-doc.py validate <requisiti.md>` | validità del documento (skill `requirements-elicitation`) | vedi quella skill |

Se uno script manca o restituisce `not_run` o `error`, dichiaralo nel report e fai a mano il controllo corrispondente: il controllo non è eseguito e non vale come successo.
