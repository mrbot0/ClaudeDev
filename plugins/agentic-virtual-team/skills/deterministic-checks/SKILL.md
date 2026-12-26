---
name: deterministic-checks
description: Method for the deterministic code checks of Agentic Virtual Team (formatter, linter, type check, tests) on changed files only; level 1 runs automatically after every Write or Edit through a hook.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# deterministic-checks

## Quando usare questa skill

Quando serve verificare in modo deterministico il codice cambiato, prima di chiedere una revisione a un agente o di chiudere una wave: formattazione e lint (livello 1), tipi (livello 2), test (livello 3), build e sicurezza (livello 4).

## I quattro livelli (13.2 del documento principale)

1. **Livello 1**: formatter in sola verifica e linter sul singolo file (`ruff-format`, `ruff`, `prettier`, `eslint` o comandi propri in `checks.level1.<linguaggio>` di `project.yaml`).
2. **Livello 2**: controllo dei tipi e test collegati ai file cambiati (strumenti in `checks.level2.<linguaggio>` di `project.yaml`).
3. **Livello 3**: suite intera e scansioni del codice (strumenti in `checks.level3` di `project.yaml`); con `--wave W` scrive i risultati per il gate della wave.
4. **Livello 4**: scansioni dinamiche, carico, SBOM e firme verso un ambiente ammesso (strumenti in `checks.level4`).

## Livello 2

Nomi noti in `checks.level2.<linguaggio>`:

- `pytest-module`: `pytest` sui test collegati a ogni file Python cambiato, cioè `tests/**/test_<nome>.py` e `<cartella del file>/test_<nome>.py` esistenti (un file `test_*.py` cambiato vale come test di sé stesso). Un file senza test collegati dà `NO_RELATED_TESTS` (avviso): scrivi il test o dichiaralo nel report.
- `mypy`: `mypy` sui file Python cambiati.
- `tsc`: `tsc --noEmit -p <tsconfig.json più vicino>` per i file TypeScript; senza `tsconfig.json` → `NO_CHECKS_CONFIGURED` (avviso).
- `vitest-module`: `vitest related --run <file>`.

Un linguaggio con file cambiati ma senza voce in `checks.level2` dà `NO_CHECKS_CONFIGURED` (avviso) con i suoi file in `where`: quei file non sono stati controllati. Se nessun linguaggio ha strumenti, l'esito è `not_run` `NO_CHECKS_CONFIGURED`.

Una voce `{name: <nome>, command: [<comando>, ..., "{files}"]}` aggiunge un comando proprio (stessa chiave del livello 1; `cmd` è accettato come sinonimo, mai insieme a `command`): l'elemento `"{files}"` diventa l'elenco dei file cambiati. Se l'elenco è lungo, i file si dividono in più chiamate dello stesso strumento sotto il limite della riga di comando (7000 caratteri per i lanciatori `.cmd`/`.bat`, 30000 negli altri casi) e l'esito si aggrega: una chiamata fallita dà `fail` (se poi scade il tempo, anche `TOOL_TIMEOUT`: alcuni file sono rimasti non controllati). Uno strumento che non parte (riga di comando troppo lunga, argomenti non ammessi) dà `TOOL_ERROR` per quello strumento soltanto; `TOOL_NOT_INSTALLED` vale solo quando l'eseguibile non si trova. Se `project.yaml` dichiara `tools.<strumento>` come lista (per esempio `tools: {pytest: [python, -m, pytest]}`), i nomi noti usano quel comando. Gli strumenti girano nella radice del progetto, senza shell; un'uscita diversa da 0 dà `CHECK_FAILED`, salvo i codici propri dei nomi noti (stati di R16: guasto dello strumento → `error`, nulla controllato → `not_run`): `pytest-module` uscita 2 (interrotto) resta `CHECK_FAILED`, 3 e 4 (errore interno, uso sbagliato) → `TOOL_ERROR`, 5 (nessun test raccolto) → `NO_TESTS_COLLECTED` (`not_run`); `mypy` uscita 2 (errore grave) → `TOOL_ERROR`. A ogni livello, un codice negativo (su POSIX: processo ucciso da un segnale) dà `TOOL_ERROR` per gli strumenti con codici propri (`pytest-module`, `pytest`, `mypy`, `osv-scanner`, `zap-baseline`, `syft`). Una voce propria `{name, command}` segue sempre la regola generale. Il tempo massimo è uno solo per tutti gli strumenti della chiamata: 300 secondi al livello 2 (`AVT_CHECK_TIMEOUT_S` lo cambia); oltre → `TOOL_TIMEOUT` e l'albero dei processi viene chiuso. L'uscita di ogni strumento è catturata fino a 2 MB per flusso (`truncated: true` se tagliata).

## Livello 3

`run --level 3 [--wave W] [--files F...]` esegue gli strumenti di `checks.level3` (lista di nomi noti o voci proprie) sull'intero progetto, nella radice, con un solo tempo massimo per tutti: 1800 secondi (`AVT_CHECK_TIMEOUT_S` lo cambia). Nomi noti:

- `pytest`: la suite intera (`pytest`); uscite come al livello 2 (3 e 4 → `TOOL_ERROR`, 5 → `NO_TESTS_COLLECTED` `not_run`).
- `vitest`: `vitest run`.
- `osv-scanner`: `osv-scanner --format json -r .`; uscita 1 (vulnerabilità) → `CHECK_FAILED`, uscita 128 (nessun file di dipendenze) → `NO_PACKAGE_SOURCES` (`not_run`), uscita 127 o oltre 128 (strumento in crash) → `TOOL_ERROR`.
- `openapi-lint`: le regole interne di `openapi-lint.py` (skill `api-design`) su ogni contratto OpenAPI (YAML, anche a flusso, o JSON con `openapi` come chiave di primo livello del documento letto) in `progetto/contratti/`, entro lo stesso tempo massimo (oltre → `TOOL_TIMEOUT`); un contratto con errori dà `CHECK_FAILED`, e così un YAML che contiene la parola `openapi` o una barra rovesciata (`\`, con cui una chiave può scriverla) ma non si può leggere, un `.json` non valido e un contratto non in UTF-8 (per esempio UTF-16: salvalo in UTF-8); nessun contratto dà `NO_CHECKS_CONFIGURED` (`not_run`). Una voce saltata sotto `progetto/contratti/` (collegamento, file o cartella illeggibile, file non regolare: `FILE_SKIPPED`) dà sempre `error` (`TOOL_ERROR`), anche se gli altri contratti, controllati lo stesso, sono in regola: copia il contratto nella cartella o sposta il collegamento. Oltre 10.000 voci o 1.000 contratti → `CONFIG_INVALID`.
- `semgrep`, `gitleaks`: gli adattatori della skill `review-security-sast` sui file di `--files` (copiati in una cartella temporanea; regole Semgrep solo locali, segreti mai mostrati). Senza `--files` → `NO_FILES` (`not_run`); Semgrep senza regole locali → `NO_RULES` (`not_run`). Ogni risultato dà `CHECK_FAILED` con `where` `<file>:<riga>`, e il risultato dello strumento ha `findings[]`. Passa sempre `--files` con i file della wave quando `checks.level3` li nomina: l'elenco `changed` di `plan-drift.py` (skill `dev-tracking`) o `git diff --name-only <base della wave>`. Il livello 3 non sa quali file sono stati cancellati: non passare i file cancellati (`git diff --name-only --diff-filter=d <base della wave>`), perché un file di `--files` che non esiste è saltato per sicurezza (`FILE_SKIPPED` "non trovato", `warning`). Il livello 3 non ha un `--diff`: una wave che ha solo cancellato file non ha nulla da passare a `--files`, `semgrep` e `gitleaks` danno `not_run` `NO_FILES` e il gate resta chiuso; serve una decisione esplicita di salto registrata dal responsabile. File dati tutti binari → `pass` con `NO_FILES` (nulla da controllare); con un solo file saltato per sicurezza (non trovato, fuori dalla radice, collegamento, oltre i tetti) e nulla controllato → `not_run` `NO_FILES`. Il risultato riporta `scanned` e `skipped`; `output` dice quanti file non sono stati controllati.

Una voce `{name: <nome>, command: [...]}` funziona come al livello 2: `"{files}"` diventa l'elenco di `--files` (senza `--files` l'elemento si toglie). Il nome è fatto di lettere, cifre, `.`, `_`, `-` (diventa il nome del file del risultato), non è un nome di dispositivo di Windows (`con`, `nul`, `com1`, …) e non si ripete; `"{files}"` non può essere il primo elemento del comando.

Con `--wave W` (forma `Wnn`, controllata prima di costruire qualunque percorso: altrimenti `ARGS_INVALID`) ogni strumento scrive `stato/wave/<W>.tools/<nome>.json`, un JSON del contratto degli script (`tool`, `version`, `status`, `summary`, `details`, `duration_ms`, più `output`, `level`, `wave` e `run_at`, l'ora d'avvio dell'esecuzione, uguale per tutti i risultati e anche per i segnaposto): lo legge `wave-gate.py`, che rifiuta un risultato precedente all'ultimo `complete` dei task. Prima di avviare gli strumenti ognuno riceve un risultato `not_run` `RUN_INCOMPLETE`, poi sostituito dal suo esito: un'esecuzione interrotta non lascia al gate un `pass` vecchio. Si scrive anche `not_run` ed `error`, che per il gate restano `REQUIRED_TOOL_NOT_RUN`. `checks.level3` vuoto dà `NO_CHECKS_CONFIGURED` (`not_run`) e non scrive nulla. Un collegamento nel percorso dei risultati dà `CONFIG_INVALID`.

## Livello 4

`run --level 4 --target <ambiente>`: `<ambiente>` è un nome di `environments` di `project.yaml` (sconosciuto → `ARGS_INVALID`). Prima di avviare qualunque strumento si controlla l'URL; `TARGET_NOT_ALLOWED` (`fail`), e nessuno strumento parte, se: l'ambiente si chiama `production` (maiuscole comprese); l'URL ha lo stesso host e la stessa porta di `production` (host confrontato in minuscolo, senza punto finale, con gli indirizzi IP nella forma canonica; porta effettiva, con 80 e 443 trattate come lo stesso servizio web; schema, credenziali, percorso e query non contano); `production` c'è ma non è un URL http/https leggibile; l'URL non è http/https, non si legge, contiene credenziali (`user@`) o una barra rovesciata; schema, host e porta non sono tra quelli di `dast_allowlist`; l'host, qui o in `production`, non è leggibile (sotto). Il messaggio dice che cosa correggere.

Forme dell'host, uguali per `environments` e `dast_allowlist`: un indirizzo IPv4 vale in ogni sua forma (`127.1`, `0x7f.0.0.1`, `2130706433` sono `127.0.0.1`), un IPv6 anche per esteso, e un IPv4 mappato (`[::ffff:127.0.0.1]`) è il suo IPv4. Sono rifiutati: un host non ASCII (scrivi la forma `xn--`), un host con `%` (caratteri codificati, zona IPv6), un host con altri segni (ammessi solo lettere, cifre, punti, `-` e `_`) e un host che finisce con un numero ma non è un IPv4 valido (`256.1.1.1`) o ha zeri iniziali (`0177.0.0.1`, `010.0.0.1`: ottali per alcuni programmi, decimali per altri). Gli strumenti ricevono l'URL con schema, host e porta nella forma controllata (`http://0x0a.1/app` diventa `http://10.0.0.1/app`); percorso, query e frammento restano come scritti. I nomi non si risolvono nel DNS: due nomi diversi della stessa macchina non sono riconosciuti, quindi non dichiarare un altro nome della produzione.

Poi si preparano tutti i comandi (una configurazione non valida dà `CONFIG_INVALID` prima di avviare qualcosa). Nomi noti in `checks.level4`:

- `zap-baseline`: `zap-baseline.py -t <url> -J report.json`, in una cartella temporanea; uscita 1 → `CHECK_FAILED`, uscita 2 (solo avvisi) → `pass` con `WARNINGS_FOUND`, uscita 3 (bersaglio irraggiungibile, docker) → `TOOL_ERROR`.
- `k6`: `k6 run --out json=<cartella temporanea>/k6.json <checks.k6_script>`; lo script legge l'URL ammesso da `__ENV.AVT_TARGET_URL`. Senza `checks.k6_script` → `NO_CHECKS_CONFIGURED` (`not_run`).
- `syft`: `syft dir:. -o json` (SBOM del progetto); ogni uscita diversa da 0 è un guasto → `TOOL_ERROR`.
- `cosign`: `cosign verify-blob --key <key> --signature <signature> <artifact>` per ogni voce di `checks.cosign` (`[{artifact, signature, key}]`, al massimo 100). Senza `checks.cosign` → `NO_CHECKS_CONFIGURED` (`not_run`).

I percorsi di `checks.k6_script` e `checks.cosign` sono relativi alla radice, dentro il progetto, file esistenti e non collegamenti (altrimenti `CONFIG_INVALID`). Una voce propria `{name, command}` può usare `"{url}"`, che diventa l'URL ammesso. Tempo massimo: 1800 secondi per tutti gli strumenti (`AVT_CHECK_TIMEOUT_S`). Un programma con percorso relativo in `tools.<strumento>` si cerca sempre nella radice del progetto.

**Tempi lunghi.** I livelli 3 e 4 possono durare fino a 1800 secondi, più di quanto il tool `Bash` di un agente aspetta: avviali in background e leggi il JSON alla fine, oppure riduci il tempo con `AVT_CHECK_TIMEOUT_S`. Nel frattempo i segnaposto `RUN_INCOMPLETE` tengono chiuso il gate della wave. `zap-baseline` e `k6` raggiungono l'URL ammesso; la rete la usano anche `osv-scanner` (livello 3, database OSV) e `cosign` se la verifica lo richiede.

## Solo i file cambiati

Passa a `--files` soltanto i file toccati dal tuo compito. I file fuori dal progetto o non trovati sono saltati con `FILE_SKIPPED` (`warning`) e contano tra i non controllati; i file di un linguaggio senza strumenti configurati danno `NO_CHECKS_CONFIGURED`.

## Comando

```
python "${CLAUDE_PLUGIN_ROOT}/skills/deterministic-checks/scripts/run-checks.py" --root "${CLAUDE_PROJECT_DIR}" run --level 1 --files src/a.py src/b.py
python "${CLAUDE_PLUGIN_ROOT}/skills/deterministic-checks/scripts/run-checks.py" --root "${CLAUDE_PROJECT_DIR}" run --level 2 --files src/a.py src/b.py
python "${CLAUDE_PLUGIN_ROOT}/skills/deterministic-checks/scripts/run-checks.py" --root "${CLAUDE_PROJECT_DIR}" run --level 3 --wave W03 --files src/a.py src/b.py
python "${CLAUDE_PLUGIN_ROOT}/skills/deterministic-checks/scripts/run-checks.py" --root "${CLAUDE_PROJECT_DIR}" run --level 4 --target staging
```

## Come leggere il JSON

- `status`: `pass` (uscita 0), `fail` (1, un controllo ha trovato problemi), `error` (2, strumento in errore o oltre il tempo: `TOOL_TIMEOUT`, `TOOL_ERROR`), `not_run` (3).
- `details[].code`: `CHECK_FAILED`, `TOOL_NOT_INSTALLED`, `TOOL_TIMEOUT`, `TOOL_ERROR`, `FILE_SKIPPED`, `NO_CHECKS_CONFIGURED`, `NO_RELATED_TESTS` (livello 2), `NO_TESTS_COLLECTED` (livelli 2 e 3), `WALK_TRUNCATED` (livello 2: oltre 10.000 voci sotto `tests/`, avviso; si usano solo i test trovati fin lì), `RUN_INCOMPLETE`, `NO_PACKAGE_SOURCES`, `NO_RULES`, `NO_FILES` e `RULES_INVALID` (livello 3), `TARGET_NOT_ALLOWED` e `WARNINGS_FOUND` (livello 4), `ARGS_INVALID`, `CONFIG_INVALID`.
- `results[]`: per ogni strumento, `tool`, `status` e `output` (le prime 20 righe); al livello 1 anche `file`, ai livelli 2 e 3 `files` (al massimo 20, `files_total` se di più), `truncated` se l'uscita è stata tagliata e `timed_out` se dopo un gruppo fallito o in errore è scaduto il tempo (con un `TOOL_TIMEOUT` in più). Al livello 3 con `--wave` il JSON ha anche `wave`.

## Strumenti mancanti

Uno strumento non installato dà `not_run`, mai `pass`. Se un controllo non è stato eseguito, scrivilo nel report; non dire "controlli superati" per ciò che non è girato.

## Il hook di livello 1

Con il plugin attivo, dopo ogni `Write` o `Edit` il hook esegue il livello 1 sul file modificato, ma solo nei progetti con `.team-memory/config/project.yaml`. Se un controllo fallisce, il hook risponde con `block` e le righe dello strumento: correggi il file prima di proseguire. Se uno strumento va in errore o oltre il tempo, il hook aggiunge un avviso al contesto. Il tempo massimo è uno solo per tutti gli strumenti di una chiamata (25 secondi, `AVT_CHECK_TIMEOUT_S` lo cambia). Gli strumenti mancanti sono silenziosi nel hook: li dichiarano il livello 2 e il gate della wave.

Fiducia: il hook esegue a ogni `Write`/`Edit` gli strumenti configurati in `.team-memory/config/project.yaml` del progetto (e le loro configurazioni). Il team va abilitato solo in repository di cui ci si fida.
