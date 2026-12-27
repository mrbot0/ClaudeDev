---
name: ci-pipeline
description: Method for Agentic Virtual Team CI/CD pipelines on GitHub Actions, GitLab CI, Azure Pipelines and Bitbucket - check levels mapped to stages, caching, matrices, environments, secrets from the secret store and a manual approval gate before production - with a linter, a declared dry run and a check for plaintext secrets and ungated production steps.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# ci-pipeline

## Quando usare questa skill

Quando scrivi o modifichi una pipeline. La precarica `CIPipelineEngineer`. Il flusso del task è in `dev-tracking`; la revisione della pipeline la fa `CICDRelease` con `review-cicd`.

## Fasi

| Fase | Quando | Contenuto |
|---|---|---|
| Verifica | ogni push | livelli 1-2: formattazione, lint, tipi, test unitari |
| Integrazione | pull request | livello 3: tutti i test, SAST, dipendenze, contratti, segreti |
| Pacchetto | merge sul ramo principale | build, immagini, SBOM, firma |
| Staging | automatico dopo il pacchetto | rilascio in staging, test di fumo, DAST, test di carico se previsti |
| Produzione | approvazione manuale | rilascio graduale, controlli di salute, rollback automatico sulle soglie |

- Prima wave: solo Verifica e Integrazione. Le altre fasi entrano quando esiste qualcosa da rilasciare: una fase vuota che riesce sempre è un falso verde.
- I comandi sono quelli di `checks` in `project.yaml`, gli stessi che si lanciano in locale: niente logica che vive solo nella pipeline.
- L'artefatto si costruisce **una volta** e si promuove per impronta. Ricostruire per la produzione rilascia qualcosa che lo staging non ha provato.
- Un controllo che può fallire senza fermare (`continue-on-error`, `allow_failure`) va dichiarato nel documento con motivo e scadenza.
- Ogni lavoro ha un tempo massimo. I rilasci nello stesso ambiente vanno in fila (`concurrency`, `resource_group`) e non si annullano a metà; le verifiche di una PR superata sì.

## Cache e matrici

- La chiave contiene l'impronta del lockfile e il sistema. La cache accelera, non trasporta: ciò che serve al lavoro dopo è un artefatto.
- Un lavoro che gira su codice di una PR esterna non scrive nella cache usata dal ramo principale.
- Matrice solo per le versioni che il progetto dichiara di sostenere. Se la verifica supera i 10 minuti, misura prima di dividere: spesso basta l'installazione dal lockfile.

## Ambienti e approvazione per la produzione

**Nessun passo rilascia in produzione senza un'approvazione manuale nella pipeline**, sul lavoro stesso e in una di queste forme (modelli in `references/`):

| Piattaforma | Nel file | Dove sta la prova |
|---|---|---|
| GitHub Actions | `environment: production` sul lavoro | impostazioni dell'ambiente: il file ha solo il nome |
| GitLab CI | `when: manual` da solo, o in `rules` con una sola regola `if` | file |
| Azure Pipelines | `dependsOn` verso un lavoro `pool: server` con il solo `ManualValidation@1` e `onTimeout: reject` | file |
| Bitbucket | `trigger: manual` sul passo | file |

- **Un ambiente protetto solo per nome non è una prova**, e nemmeno un'approvazione con condizioni, regole in più, `extends`, `include` o condivisa con un altro rilascio: lo script dà `APPROVAL_NOT_VERIFIABLE`. Se puoi, riscrivila nella forma prevista. Per le impostazioni della piattaforma chiedi "tramite il manager" la conferma di chi la amministra e scrivi nel report chi l'ha data e quando; altrimenti scrivi "protezione non verificata".
- Il sì allo staging non vale per la produzione.
- L'approvazione nella pipeline si aggiunge a quella registrata dal team (`user-checkpoint`), non la sostituisce. Scrivere la pipeline non ti autorizza ad avviare il rilascio.

**Quali lavori rilasciano in produzione lo dichiari tu**, perché dal testo non si capisce con certezza. In `project.yaml` **ogni** lavoro del file sta in una delle due liste:

```yaml
checks:
  pipelines:
    .gitlab-ci.yml:
      production: [produzione]
      other: [verifica, integrazione, pacchetto, staging]
```

1. Lancia `secret-refs.py`: elenca i lavori da classificare.
2. Leggi ogni lavoro **e gli script, i modelli e le azioni che chiama**. In `production` va tutto ciò che cambia la produzione: rilasci, migrazioni, infrastruttura, contenuti pubblicati. Nel dubbio, `production`.
3. Fai confermare l'elenco all'utente "tramite il manager" prima di scriverlo, e di nuovo quando un lavoro cambia o si aggiunge. Non spostare un lavoro in `other` per far passare il controllo.

## Segreti

- Solo dal deposito della piattaforma o da uno esterno, e solo nel passo che li usa. Per il cloud l'identità federata, non chiavi a lunga durata.
- Mai in chiaro: nemmeno in uno script, in un valore predefinito (`${DB_PASSWORD:-prova}`), in un commento o per un database di test. Per un contenitore di test genera la password nel lavoro (`openssl rand -hex 16`).
- Mai come argomento di un comando, dove finisce nei log e nell'elenco dei processi: `--password-stdin`, un file, una variabile.
- Un segreto trovato nel file va tolto **e revocato**: resta nella storia di git.

`docs/pipeline.md` (o il percorso indicato nel brief) elenca le fasi e i **nomi** dei segreti, tra apici inversi, mai i valori:

```markdown
| Segreto | Serve a | Ambiente | Responsabile |
|---|---|---|---|
| `REGISTRY_TOKEN` | pubblicare le immagini | pacchetto | piattaforma |
```

## Script

```
python "${CLAUDE_PLUGIN_ROOT}/skills/ci-pipeline/scripts/pipeline-lint.py" --root "${CLAUDE_PROJECT_DIR}" --path <file o cartella> [--platform github|gitlab|azure|bitbucket]
```

```
python "${CLAUDE_PLUGIN_ROOT}/skills/ci-pipeline/scripts/secret-refs.py" --root "${CLAUDE_PROJECT_DIR}" --path <file o cartella> [--docs docs/pipeline.md]
```

```
python "${CLAUDE_PLUGIN_ROOT}/skills/ci-pipeline/scripts/pipeline-dryrun.py" --root "${CLAUDE_PROJECT_DIR}" --path <file o cartella>
```

| Comando | Cosa fa | Codici |
|---|---|---|
| `pipeline-lint.py --path P [--platform X]` | struttura YAML; per GitHub anche actionlint | `LINT_ERROR` (`fail`); `PIPELINE_NOT_EVALUATED`, `TOOL_NOT_INSTALLED` (avviso, `not_run`); `TOOL_ERROR`, `TOOL_TIMEOUT` (`error`) |
| `secret-refs.py --path P [--docs D]` | segreti in chiaro, nomi non documentati, produzione senza approvazione | `PLAINTEXT_SECRET`, `UNKNOWN_SECRET_REF`, `PROD_WITHOUT_APPROVAL_GATE`, `JOB_MISCLASSIFIED` (`fail`); `JOB_NOT_CLASSIFIED`, `APPROVAL_NOT_VERIFIABLE`, `PIPELINE_NOT_EVALUATED` (avviso, `not_run`); `CONFIG_INVALID` (`error`) |
| `pipeline-dryrun.py --path P` | avvia la prova a secco dichiarata nel progetto | `DRYRUN_FAILED` (`fail`); `DRYRUN_UNAVAILABLE`, `TOOL_NOT_INSTALLED` (avviso, `not_run`); `CONFIG_INVALID`, `TOOL_ERROR`, `TOOL_TIMEOUT` (`error`) |

Comuni: `INPUT_NOT_FOUND`, `INPUT_OUTSIDE_ROOT`, `INPUT_UNREADABLE`, `INPUT_INVALID`, `INPUT_TOO_LARGE` (`fail`); `NO_FILES`, `FILE_UNSUPPORTED`, `FILE_SKIPPED` (avviso, `not_run`).

La piattaforma si riconosce dal percorso (`.github/workflows/`, `.gitlab-ci.yml`, `azure-pipelines.yml`, `bitbucket-pipelines.yml` e simili). Per un file con un altro nome indica il file e `--platform`. In una cartella si leggono solo i file riconosciuti.

**`pipeline-lint.py`**
- Fuori da GitHub il massimo è `not_run`: controlla chiavi obbligatorie, chiavi ripetute, `needs` e `dependsOn` verso voci inesistenti, non i valori. Per una prova completa serve quella della piattaforma.
- actionlint gira come in `review-cicd`: senza shellcheck, senza le configurazioni del progetto.

**`secret-refs.py`**
- **Che cosa prova un `pass`**: i lavori dichiarati in `production` hanno l'approvazione scritta nel file. Non prova che la classificazione sia giusta: è di chi l'ha scritta. Riportalo così nel report.
- Lavori in `production`, o con un ambiente di produzione nel campo della piattaforma: senza approvazione `PROD_WITHOUT_APPROVAL_GATE`, con una che non si può provare `APPROVAL_NOT_VERIFIABLE`.
- Un lavoro che non sta in nessuna delle due liste è `JOB_NOT_CLASSIFIED`, qualunque cosa faccia: così uno aggiunto dopo si vede sempre. Hanno la loro voce anche le parti di altri file (`include` in GitLab, `extends` e i `template` in Azure, le pipeline importate in Bitbucket) e ciò che sta al posto di un lavoro e non si legge: `${{ parameters.x }}`, una chiave `${{ if }}` nella radice, una fase senza lavori, un `!reference`.
- In `other` un lavoro con un ambiente di produzione è `JOB_MISCLASSIFIED`; se l'ambiente si calcola (`${{ matrix.e }}`) è `PIPELINE_NOT_EVALUATED`, tranne gli ambienti di anteprima `review/…` e `preview/…`. Un nome che il file non ha, o in tutte e due le liste, è `CONFIG_INVALID`: aggiorna la voce quando rinomini un lavoro.
- Non legge gli script, le azioni e i modelli che un lavoro chiama, e non si accorge se un lavoro già classificato ora fa altro: leggili tu, e rileggi la classificazione quando cambiano.
- Segreti: giudica un valore se il nome **finisce** con una parola da segreto (`DB_PASS`, `STRIPE_KEY`, `API_TOKEN`, `CREDENTIALS`), non `TOKEN_URL` o `MAX_TOKENS`. `key` conta solo dopo una parola di un elenco chiuso (`api`, `access`, `private`, `signing`, `stripe`…): un `ACME_KEY` sfugge. `CREDENTIALS: aws-prod`, `--secret=db-password` e `existingSecret=api-db` possono essere nomi: è `PIPELINE_NOT_EVALUATED`. Lo è anche un valore che unisce testo e riferimenti, e così `$nome` senza graffe se non è tutto maiuscolo né dichiarato nel file; un numero puro o il percorso di un file non è un rilievo. Un valore con un nome neutro (`X: hunter2`) sfugge: per una ricerca completa c'è gitleaks (`review-security-sast`).
- Fuori da GitHub un segreto usato si distingue da una variabile normale solo dal nome.
- Il rilievo riporta riga e nome, mai il valore: fallo anche tu.

**`pipeline-dryrun.py`** non esegue i passi. Avvia solo il comando scritto in `checks.pipeline_dryrun` di `project.yaml`, e solo se coincide **per intero** con una di queste forme:

```yaml
checks:
  pipeline_dryrun:
    github: [act, -n, -W, "{file}"]        # oppure --dryrun al posto di -n
    gitlab: [glab, ci, lint, "{file}"]
```

- Un'opzione in più, un altro ordine, un percorso al posto del nome (`./act`), un programma che sta nel progetto, o un `.actrc` nella radice danno `DRYRUN_UNAVAILABLE`: potrebbero far partire i passi veri o un esito finto. Non aggirarlo lanciando il comando a mano.
- Dichiara il comando solo se l'utente è d'accordo, perché nessuno dei due resta in locale. `glab ci lint` manda il file a GitLab con l'accesso dell'utente. `act` può contattare Docker e scaricare le azioni.
- `gitlab-ci-local` non si usa, nemmeno con `--preview` o `--list`: valuta le espressioni `rules:if` del file come codice sulla macchina e scarica gli `include`.
- `act` prova un solo evento: quello del flusso se è uno, altrimenti `push`. Se gli eventi sono più d'uno e manca `push` non parte (`DRYRUN_UNAVAILABLE`); un `pass` non copre gli altri eventi. `act` parte con una cartella utente vuota, così le opzioni personali non contano.
- Azure e Bitbucket non hanno una forma nota: nel report scrivi "prova a secco non eseguita".

`not_run` ed `error` non sono un successo: scrivi nel report che cosa non è stato controllato e fai la checklist di queste pagine.

## Riferimenti

Carica solo quello della piattaforma in uso.

- `references/github-actions.md`
- `references/gitlab-ci.md`
- `references/azure-pipelines.md`
- `references/bitbucket.md`
