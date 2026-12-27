---
name: dependency-management
description: Dependency method for the Agentic Virtual Team - update policy, manifest and lockfile alignment, checks on new dependencies (reason, licence, known vulnerabilities), reproducible installs without third-party install scripts, lockfile conflicts - with one reference per ecosystem.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# dependency-management

## Quando usare questa skill

Quando controlli, aggiungi o aggiorni le dipendenze di un progetto. La precarica `DependencyManager`.

## Politica degli aggiornamenti

| Tipo | Azione |
|---|---|
| patch | automatico se i test passano |
| minor | a gruppi per ecosistema, automatico se i test passano |
| major | uno alla volta, con il riassunto delle note di rilascio e delle modifiche incompatibili; approvazione dell'utente |
| sicurezza | priorità massima; anche major, con approvazione |

- Prima della 1.0 il passaggio 0.2 → 0.3 conta come major: per npm e Cargo può cambiare l'API.
- `deps-update.py apply` chiede l'approvazione per ogni major, senza giudicare se il progetto usa le API cambiate: quello lo scrivi tu nella domanda.
- La distanza si misura dalla versione installata per il tuo manifest, non da ciò che la proposta dichiara.
- L'approvazione va usata prima che la voce entri in un commit: dopo dà `APPROVAL_COMMITTED` e se ne chiede una nuova.
- La domanda dell'approvazione contiene, per ogni major, la riga `approval_line` della proposta: da sola su una riga e identica. Se la cartella non è la radice la riga finisce con il suo nome: `npm: alfa 1.4.0 -> 2.0.0 (web)`. `MAJOR_NEEDS_APPROVAL` la ripete. In YAML usa un blocco, perché la riga contiene `: `:

```yaml
question: |
  Aggiornare alfa? La 2.x toglie la funzione `vecchia`, che il progetto non usa.
  npm: alfa 1.4.0 -> 2.0.0
```

- Le opzioni sono `approve` e `reject`. Vale solo la risposta `approve`: ogni altra dà `APPROVAL_NEGATIVE`.

## Manifest e lockfile allineati

```
python "${CLAUDE_PLUGIN_ROOT}/skills/dependency-management/scripts/deps-check.py" --root "${CLAUDE_PROJECT_DIR}"
```

Legge soltanto: nessun comando, nessuna rete.

- `LOCK_OUT_OF_SYNC`: rigenera il lockfile con il gestore.
- `MISSING_DEPENDENCY`: il codice importa un pacchetto non dichiarato, che funziona solo perché lo porta un altro. Dichiaralo. È un errore solo per un'importazione certa: a livello di modulo, senza condizioni, fuori dai file di build e di configurazione. È un avviso dentro `try`, `if`, funzioni e `import type`, in `setup.py`, `conf.py`, `*.config.*`, e per un nome Python sconosciuto quando una dipendenza dichiarata non risulta usata. Leggi anche gli avvisi: possono essere veri.
- Dei `tsconfig.json` si seguono solo i percorsi relativi dentro il progetto, senza collegamenti.
- Limiti delle importazioni: un nome uguale a una cartella o a un file accanto al manifest, in `src/` o in `baseUrl` si considera del progetto; gli alias si leggono dai `tsconfig.json`. Quelli di Vite, webpack, altri bundler e jest non si leggono: se una loro configurazione ne ha, ogni nome non dichiarato di quel pacchetto è solo un avviso. Se un errore è un falso positivo porta la prova nel report e chiudi con `DONE_WITH_CONCERNS`.
- `UNUSED_DEPENDENCY` è un avviso: un plugin, un tipo o uno strumento da riga di comando non compare tra le importazioni. Cerca il nome nelle configurazioni prima di toglierlo.
- `VERSION_CONFLICT`: due richieste senza versioni in comune. Tra pacchetti diversi di un progetto npm o Cargo è un avviso, perché le due versioni possono convivere.
- `IMPORTS_NOT_CHECKED`: le importazioni di Go e Cargo non si leggono. Il riepilogo lo ripete: un `pass` lì vale solo per manifest e lockfile. Usa i comandi della guida.
- `PARSE_ERROR`: un file di codice non si legge, quindi l'esito è `not_run`.

## Dipendenze nuove

Prima di accettarne una rispondi a tre domande e scrivi le risposte nel report.

1. **Motivo.** La libreria standard o una dipendenza già presente non basta? Una sola funzione non giustifica un pacchetto.
2. **Licenza.** Trova l'espressione SPDX nel registro o nel pacchetto, poi confrontala con quella del progetto:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/dependency-management/scripts/license-check.py" --root "${CLAUDE_PROJECT_DIR}" --license "MIT OR Apache-2.0" --project-license "proprietary"
```

3. **Vulnerabilità.** Aggiungi il pacchetto con il comando che cambia solo manifest e lockfile, poi:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/dependency-management/scripts/advisories.py" --root "${CLAUDE_PROJECT_DIR}" --manifest package.json
```

Controlla anche il nome lettera per lettera, la pagina del progetto e la data dell'ultimo rilascio: un nome quasi uguale a uno famoso è un attacco comune.

`license-check.py` usa una tabella locale per il caso di una libreria non modificata e distribuita con il progetto. Non è un parere legale. Una licenza, un'eccezione o un'espressione che non conosce dà `LICENSE_UNKNOWN`, mai compatibile: la decisione è dell'utente. Con `verdict` `compatible` leggi anche `notes`, che elenca le condizioni.

`advisories.py` controlla le versioni del lockfile, anche se gli dai il manifest. Con un file requirements serve `==` per ogni voce, anche dei file inclusi: senza, o con un include remoto o una voce senza nome, l'esito è `not_run` `NO_PACKAGE_SOURCES`. Se `osv-scanner.toml` accanto al lockfile esclude delle vulnerabilità, `ADVISORY_EXCEPTIONS` le elenca con il motivo e l'esito non è mai `pass`: riporta l'elenco all'utente. Vale come eccezione anche una chiave che lo script non conosce.

## Installazione riproducibile

```
python "${CLAUDE_PLUGIN_ROOT}/skills/dependency-management/scripts/lock-verify.py" --root "${CLAUDE_PROJECT_DIR}"
```

Che cosa esegue e che cosa prova davvero:

| Gestore | Comando | Limite |
|---|---|---|
| npm | `npm ci --dry-run --ignore-scripts` | Gira in una cartella temporanea con le copie di manifest, lockfile e `.npmrc`: alcune versioni di npm cancellano `node_modules` anche con `--dry-run`. Prova che lockfile e manifest coincidono. Non scarica i pacchetti, quindi non ne verifica le impronte: lo fa `npm ci`. |
| uv | `uv lock --check --no-build` | Non parte se un progetto locale, anche nominato solo in `tool.uv.sources`, ha metadati calcolati (`project.dynamic`) o solo in `tool.poetry`: uv ne eseguirebbe la build anche con `--no-build`. |
| poetry | `poetry --no-plugins check --lock` | Confronta solo manifest e lockfile. |
| Cargo | `cargo metadata --locked` | Non compila. Può scaricare i pacchetti. |
| Go | `go mod verify` | Controlla i moduli già scaricati nella cache. |
| requirements | nessun comando | Serve `==` per ogni pacchetto; senza `--hash` c'è un avviso. |

Nessuno script di installazione di terzi parte: `--ignore-scripts` per npm ovunque, `--no-build` per uv, nessuna versione di Python o di Go scaricata. Dove non si può garantire, l'esito è `not_run` `UNSAFE_COMMAND` con il motivo.

Anche la configurazione del progetto può far partire un programma. Gli script tolgono le variabili d'ambiente che spostano il lavoro altrove (`UV_PROJECT`, `GOFLAGS`, `npm_config_prefix`...) e si comportano così:

Nessun gestore parte se manifest, lockfile o configurazione contengono in un punto qualsiasi un percorso di rete (`//server/x`, `file://server/x`) o dipendenze fuori dal progetto (`../../x`): su Windows aprire un percorso di rete manda le credenziali a quel server. Vale anche per i pacchetti locali che nominano. I campi descrittivi (`description`, `scripts`, `repository`...) non contano.

**Lanciare un gestore di pacchetti su un progetto di cui non ti fidi resta un rischio.** Questi controlli lo riducono, non lo eliminano: chiedi conferma all'utente prima di farlo.

| File | Rifiutato (`UNSAFE_COMMAND`) | Non controllato |
|---|---|---|
| `.npmrc`, anche nelle cartelle sopra fino alla radice del progetto | `git`, `script-shell`, `node-options`, `prefix`, `global` e simili | registri, proxy e certificati; il `.npmrc` dell'utente |
| `.cargo/config.toml`, `rust-toolchain.toml` | `rustc*`, `credential-*`, `include`, compilatore con un percorso | `linker` e `runner`, che partono solo con i test; la configurazione dell'utente |
| `pyproject.toml`, `.python-version` | metadati da calcolare, sorgenti locali da compilare, interprete con un percorso, plugin di poetry | `uv.toml`. Un `.venv` del progetto non si usa: uv riceve una cartella nuova |
| `go.mod` | `replace` fuori dal progetto | `replace` verso una cartella del progetto; `go.work` si ignora |

## Aggiornamenti

Scrivi le proposte. Senza `--kind` cerca patch, minor e major; `security` parte dagli avvisi di `osv-scanner`:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/dependency-management/scripts/deps-update.py" --root "${CLAUDE_PROJECT_DIR}" propose --kind security
```

Non tocca il progetto: crea un file per gruppo in `.team-memory/stato/dipendenze/`. Poi applica una proposta per volta:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/dependency-management/scripts/deps-update.py" --root "${CLAUDE_PROJECT_DIR}" apply --proposal .team-memory/stato/dipendenze/npm-minor-0817532fdad4.json --branch deps/npm-minor
```

Per un major aggiungi `--approval APR-0007`.

Come lavora `apply`:

1. Rifiuta un albero con modifiche o file non tracciati, un merge o un rebase in corso, un ramo che esiste già.
2. Crea il ramo in una cartella temporanea (`git worktree`). Il tuo ramo e i tuoi file non cambiano mai, neanche se il processo si interrompe. Fuori da Windows la cartella sta in `~/.cache/avt` (o `$XDG_CACHE_HOME/avt`), non in `/tmp`: se quella cartella o una sopra è scrivibile da altri utenti l'esito è `not_run` `ENV_NOT_READY`.
3. Aggiorna manifest e lockfile, installa senza script e lancia i test di `checks.level3` (`pytest`, `vitest` e i comandi del progetto).
4. Se tutto passa lascia sul ramo un solo commit con manifest e lockfile. Se qualcosa fallisce toglie ramo e cartella.

Da sapere:

- Se nel lockfile nuovo un pacchetto qualsiasi, anche indiretto, cambia major senza approvazione, l'aggiornamento si annulla con `UPDATE_FAILED` e l'elenco. Succede con un intervallo largo come `>=1.0.0`: aggiorna il pacchetto che lo dichiara.
- Una copia annidata vulnerabile, o un pacchetto indiretto in più copie, non si aggiorna da sola: `VULNERABLE` lo dice e il manifest non cambia. Lo stesso vale per `stdlib` e `toolchain` di Go: aggiorna la direttiva `go`.
- Gli hook di git (`pre-commit`, `post-checkout`...) e i filtri dell'utente o del progetto partono anche nella cartella temporanea, come a ogni commit: non si disattivano, perché il progetto perderebbe un controllo.
- Dopo un successo resti sul tuo ramo. Unisci con `git merge --ff-only deps/npm-minor`, poi togli il ramo.
- Le proposte dello stesso lockfile toccano le stesse righe: applicane una, uniscila, poi ripeti `propose`. Altrimenti la successiva dà `PROPOSAL_STALE` o un conflitto.
- I test devono passare già prima. Un test rotto da tempo sembra colpa dell'aggiornamento.
- I file non tracciati (`.env`) nella cartella temporanea non ci sono: un test che ne ha bisogno fallisce.
- I pacchetti che compilano una parte nativa durante l'installazione restano incompleti, perché i loro script non partono.
- I test eseguono il codice delle versioni nuove, e con Cargo anche `build.rs`. È inevitabile: per questo proposta e licenze si guardano prima.
- Se il processo viene ucciso a metà possono restare la cartella `avt-deps-*` e il ramo: `git worktree list` li mostra.

`UPDATE_UNSUPPORTED` indica ciò che lo script non aggiorna: requirements, poetry, Maven, Gradle, NuGet, specifiche che riscriverebbe male. Segui la guida dell'ecosistema su un ramo nuovo.

## Conflitti sui lockfile

Mai risolverli a mano. Risolvi il manifest, riparti dal lockfile di uno dei due rami e rigeneralo con il gestore. Poi `deps-check.py`, `lock-verify.py` e i test.

## Script

| Comando | Cosa fa | Codici |
|---|---|---|
| `deps-check.py` | manifest, lockfile e importazioni | `LOCK_OUT_OF_SYNC`, `MISSING_DEPENDENCY`, `VERSION_CONFLICT`; avvisi `UNUSED_DEPENDENCY`, `DUPLICATE_DEPENDENCY`, `IMPORTS_NOT_CHECKED`; `not_run` `PARSE_ERROR`, `NO_PACKAGE_SOURCES`, `ECOSYSTEM_UNSUPPORTED`, `PARSER_MISSING` |
| `lock-verify.py` | installazione dal lockfile, senza installare | `NOT_REPRODUCIBLE` (anche avviso, senza impronte), `HASH_MISMATCH`; `not_run` `ENV_NOT_READY`, `TOOL_NOT_INSTALLED`, `REGISTRY_UNREACHABLE`, `UNSAFE_COMMAND` |
| `advisories.py --manifest F` | vulnerabilità note, con `osv-scanner` | `VULNERABLE`; `not_run` `ADVISORY_EXCEPTIONS`, `TOOL_NOT_INSTALLED`, `NO_PACKAGE_SOURCES`, `REGISTRY_UNREACHABLE` |
| `license-check.py --license L --project-license P` | compatibilità delle licenze | `LICENSE_INCOMPATIBLE`, `LICENSE_UNKNOWN` |
| `deps-update.py propose [--kind patch/minor/major/security]` | scrive le proposte | `not_run` `ENV_NOT_READY`, `UPDATE_UNSUPPORTED`, `UNSAFE_COMMAND`; `VULNERABLE` se la correzione non è automatica |
| `deps-update.py apply --proposal F --branch B [--approval APR-n]` | applica su un ramo nuovo | `MAJOR_NEEDS_APPROVAL`, `TESTS_FAILED_AFTER_UPDATE`, `UPDATE_FAILED`, `PROPOSAL_STALE`, `TREE_NOT_CLEAN`, `GIT_OPERATION_IN_PROGRESS`, `BRANCH_INVALID`, `GIT_FAILED`; avviso `CLEANUP_INCOMPLETE`; `not_run` `ENV_NOT_READY`, `NO_CHECKS_CONFIGURED`, `UPDATE_UNSUPPORTED`, `UNSAFE_COMMAND` |

Un `not_run` o un `error` non è un successo: dichiaralo nel report.

## Riferimenti

Carica solo la guida dell'ecosistema in uso.

- `references/npm.md`
- `references/pip-uv-poetry.md`
- `references/maven-gradle.md`
- `references/nuget.md`
- `references/cargo.md`
- `references/go-mod.md`
