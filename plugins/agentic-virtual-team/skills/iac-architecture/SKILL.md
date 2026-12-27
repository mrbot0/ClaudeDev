---
name: iac-architecture
description: How the Agentic Virtual Team designs infrastructure as code before release - tool choice, module and environment layout, protected remote state, pinned versions, mandatory tags, policy-as-code and the plan-review-apply flow - with a structure check for Terraform and OpenTofu that never runs plan or apply.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# iac-architecture

## Quando usare questa skill

In fase `architettura` quando l'infrastruttura è gestita come codice, nel passaggio tra cloud e nella revisione di un IaC esistente. La precarica `IaCArchitect`. Qui si progetta: applicare l'infrastruttura spetta a `InfrastructureProvisioning`, nel rilascio (agente non ancora disponibile: fino ad allora applica l'utente).

## 1. Scelta dello strumento

Uno strumento imposto dall'utente o già in uso vince, salvo un requisito che non può soddisfare. Altrimenti:

| Situazione | Strumento | Attenzione a |
|---|---|---|
| Più provider, o nessuna preferenza | Terraform o OpenTofu | licenza: Terraform dalla 1.6 è BUSL, OpenTofu è MPL 2.0; dopo la divisione le funzioni nuove non coincidono |
| Il gruppo vuole un linguaggio di programmazione e i test di quel linguaggio | Pulumi | logica complessa nell'infrastruttura; servizio di stato da scegliere |
| Solo AWS, senza stato da gestire | CloudFormation o CDK | tempi dei rollback, risorse nuove in ritardo |
| Solo Azure | Bicep | niente fuori da Azure e dai servizi collegati |
| Solo Google Cloud | Terraform o Infrastructure Manager | non proporre Deployment Manager: supporto cessato il 31/03/2026, estensione al massimo fino al 31/03/2027, non disponibile a clienti nuovi (docs.cloud.google.com/deployment-manager/docs/deprecations). Chi lo usa passa a Infrastructure Manager con DM Convert |
| Configurazione di server già esistenti | Ansible, accanto a uno dei precedenti | non sostituisce la creazione delle risorse |

La scelta è un ADR con le alternative scartate. Licenza, versione e fine supporto li conferma `TechnologyAdvisor` tramite il manager: qui sopra è un punto di partenza, non una fonte.

**Quando l'IaC non serve**: una sola applicazione su una piattaforma gestita, un ambiente, nessuna rete propria. Dillo, con il costo di aggiungerlo dopo.

## 2. Struttura

```
infra/
  ambienti/
    sviluppo/main.tf
    produzione/main.tf
  moduli/
    archivio/{main,variables,outputs}.tf
```

- **Un ambiente è una cartella** con il suo stato, le sue credenziali e, se si può, il suo account. I workspace di Terraform condividono backend e permessi: non separano la produzione.
- Gli ambienti chiamano gli stessi moduli con valori diversi. Una differenza tra ambienti è un valore, non un `if` nel modulo.
- Un ambiente grande si divide in strati con stati propri (`produzione/rete`, `produzione/applicazione`): si dividono le cose che cambiano a ritmi diversi, o che un errore non deve toccare insieme.
- **Un modulo** nasce al secondo uso reale o per una regola che deve valere ovunque. Un modulo che avvolge una sola risorsa e ne ripete gli argomenti è peso inutile.
- Nel modulo: variabili con tipo e descrizione, uscite con descrizione, nessun `backend`, nessuna configurazione del provider. Fanno eccezione le sue sottocartelle `esempi`, `examples`, `test` e `tests`, che sono radici di prova: lì lo script ammette il blocco `provider`.

Esempio completo in `references/esempio-iac/`.

## 3. Versioni

| Dove | Provider | Moduli esterni |
|---|---|---|
| Ambienti | limite superiore: `~> 5.80` | `version` con limite superiore, o `?ref=v1.2.0` (versione completa, anche con un prefisso corto: `rete-v1.2.0`) o commit intero |
| Moduli | solo il minimo: `>= 5.80`, così l'ambiente decide | come sopra |

`.terraform.lock.hcl` va nel repository, uno per ambiente: è lui che fissa versione esatta e impronte. L'ambiente fissa anche i provider usati solo dai moduli che chiama. `ref=main`, `ref=v1.2` e `ref=release/1.2` non sono versioni. Un ramo chiamato `v1.2.0` non si distingue da un'etichetta: nel dubbio usa il commit.

## 4. Stato

Lo stato contiene segreti in chiaro, anche quelli marcati `sensitive`: chi lo legge ha le credenziali.

- Remoto, cifrato, con blocco e versioni precedenti conservate. Accesso in lettura ai soli ruoli che applicano.
- S3: `encrypt = true` e `use_lockfile = true` (da Terraform 1.10, stabile dalla 1.11). `dynamodb_table` è deprecato dalla 1.11: funziona ancora con un avviso, lo script lo accetta, ma nei progetti nuovi usa `use_lockfile`. GCS, Azure Blob e HCP Terraform cifrano e bloccano da soli.
- Un contenitore o almeno una chiave diversa per ambiente. La cartella che crea il contenitore dello stato è l'unica con stato locale: tienila fuori da `--path` e scrivilo in `iac.md`.
- Risorse che non si devono perdere: `prevent_destroy` e protezione dalla cancellazione del provider.

## 5. Etichette e segreti

- Etichette obbligatorie: `app`, `environment`, `owner`, `cost-center`, `managed-by`, le stesse di `cloud-platform`. Si mettono una volta nel provider (`default_tags` in AWS, `default_labels` in Google); in Azure su ogni risorsa, da una mappa comune.
- Nessun segreto nei file, nei `tfvars` o nei valori predefiniti: si crea il contenitore del segreto e il valore lo scrive l'utente, oppure si legge dal gestore dei segreti. Preferisci identità temporanee.

Sbagliato: `password = "Estate2026"`. Giusto: `manage_master_user_password = true`, o una variabile `sensitive` senza valore predefinito.

## 6. Policy-as-code

Poche regole che bloccano, ognuna con un requisito o una minaccia: archivi pubblici, porte di amministrazione aperte a Internet, cifratura spenta, etichette assenti, aree geografiche non ammesse. Le altre avvisano. Le regole Rego stanno in `progetto/architettura/iac-esempi/policy/`, ognuna con un caso che passa e uno che fallisce, e si applicano al piano in JSON.

## 7. Flusso di applicazione

1. Richiesta di modifica: formato, `validate`, controlli statici, policy, `plan` con credenziali di sola lettura.
2. Una persona legge il piano. Ogni **distruzione o sostituzione** si motiva per iscritto.
3. `apply` del **piano salvato e approvato**, dalla pipeline, con identità temporanea; la produzione chiede un'approvazione in più.
4. Un `plan` periodico cerca le modifiche fatte a mano. Si riportano nel codice o si annullano, non si ignorano.

Il ritorno indietro è applicare la versione precedente: per i dati serve un ripristino, scritto in `iac.md`.

## 8. Contenuto di `iac.md`

Strumento e motivo (ADR); cartelle, ambienti e account; stato e chi può leggerlo; versioni e come si aggiornano; etichette; segreti; policy; flusso di applicazione; costi da stimare; che cosa resta da verificare.

## Script e strumenti

```
python "${CLAUDE_PLUGIN_ROOT}/skills/iac-architecture/scripts/iac-structure-check.py" --root "${CLAUDE_PROJECT_DIR}" --path .team-memory/progetto/architettura/iac-esempi
```

| Comando | Cosa fa | Codici |
|---|---|---|
| `iac-structure-check.py --path C [--env-dir ambienti] [--module-dir moduli] [--tags a,b]` | legge i file `.tf`, `.tofu` e `.tfvars`; non esegue Terraform | `PROVIDER_NOT_PINNED`, `MODULE_NOT_PINNED`, `MODULE_STRUCTURE`, `STATE_NOT_PROTECTED`, `ENVIRONMENTS_NOT_SEPARATED`, `TAGS_MISSING`, `SECRET_LITERAL`, `PATH_NOT_FOUND`, `INPUT_TOO_LARGE` (`fail`); `IAC_NOT_EVALUATED`, `FILE_SKIPPED`, `NO_FILES` (avviso, `not_run`) |

- Ogni cartella con file `.tf` fuori da `--module-dir` è trattata come radice: vuole stato e versioni con limite. Un IaC esistente con altri nomi si controlla con `--env-dir` e `--module-dir`.
- `IAC_NOT_EVALUATED` toglie il `pass`: file JSON o `override`, stato completato da `-backend-config`, etichette calcolate, `terraform.workspace`, segreti composti da più parti, Azure, Pulumi, Bicep, Terragrunt. Guarda quei punti a mano e scrivi l'esito nel report.
- `SECRET_LITERAL`: il nome dell'attributo, della variabile o della coppia `name`/`value` contiene una parola da segreto (`password`, `secret`, `token`, `api_key`...) e nel valore c'è una stringa scritta a mano, anche dentro una funzione, un elenco o un ramo di `? :`. Fanno eccezione i confronti `==` e `!=`, le chiavi di `x["..."]` e di `lookup`, i valori `required`, `optional`, `enabled`, `disabled` e le unità di tempo (`minutes`), e i nomi che finiscono con `name`, `id`, `arn`, `ref`, `from`, `path`, `endpoint`, `url`, `uri`, `audience`, `version`, `type`, `ttl`, `expiration`, `policy`, `permission`: dicono dove sta il segreto, non qual è. In un oggetto conta il nome di ogni voce: `secret_string = jsonencode({ username = "app", password = ... })` si giudica su `password`. Solo se il nome finisce con `passwords` o `passphrases` ogni valore della mappa è una password (`passwords = { db = "..." }`); in una mappa o in un elenco `secrets`, `tokens`, `api_keys`, `credentials` una stringa scritta sotto una chiave che non è un riferimento è `IAC_NOT_EVALUATED`: guardala a mano. `secret = "nome-del-segreto"` resta un falso allarme: usa un riferimento alla risorsa o spiegalo nel report; non rinominare per nasconderlo. Per una ricerca più ampia usa `gitleaks-adapter.py` (skill `review-security-sast`).
- Non vede le etichette tolte o cambiate su una singola risorsa, né i permessi: le politiche si controllano con `iam-lint.py` (skill `cloud-platform`).

Strumenti esterni, se installati; altrimenti il controllo è `not_run` e lo dichiari:

| Comando | Note |
|---|---|
| `terraform fmt -check -recursive <cartella>` | senza rete; stampa i file da sistemare |
| `terraform init -backend=false` e poi `terraform validate`, in ogni ambiente | `init` **scarica provider e moduli** e scrive `.terraform/`: solo con il consenso dell'utente alla rete, su una copia temporanea |
| tflint e checkov | con `cicd-lint.py` (skill `review-cicd`) sui file `.tf` |
| `conftest verify --policy <cartella>` | prova le regole con i loro test; `conftest test <piano.json> --policy <cartella>` le applica |

Con OpenTofu il comando è `tofu`. Mai `plan` o `apply` in questa fase.

Se uno script manca o dà `not_run`, dichiaralo nel report: il controllo non è eseguito e non è un successo.

## Riferimenti

- `references/esempio-iac/`: due ambienti e un modulo, validi per `iac-structure-check.py`.
