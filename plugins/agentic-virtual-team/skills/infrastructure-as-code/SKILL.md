---
name: infrastructure-as-code
description: How the Agentic Virtual Team writes, validates, plans and applies Terraform or OpenTofu per environment during release - modules, protected state, tags, secrets, change plans bound to an approval, and drift - with read-only scripts for validate, plan and drift that never apply.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# infrastructure-as-code

## Quando usare questa skill

Nel rilascio, in una wave che introduce risorse nuove e quando c'è una deriva. La precarica `InfrastructureProvisioning`. Strumento, cartelle, stato e convenzioni li ha già decisi `IaCArchitect` in `progetto/architettura/iac.md` (skill `iac-architecture`): qui si scrive il codice, si controlla e si prepara il piano. Se `iac.md` manca, chiedilo tramite il manager; non inventare la struttura.

## 1. Regole che non si discutono

- Nessuno script applica. `apply` è un comando che esegui tu, solo sul **piano salvato**: in sviluppo e staging in autonomia, in produzione dopo `approval.py check` (§5). Mai `apply` senza un file di piano, mai `-auto-approve`, mai `destroy`.
- `plan` non è innocuo: esegue il codice dei provider e delle fonti dati (`external` avvia un programma qualsiasi), legge lo stato, che contiene segreti in chiaro, e contatta il cloud. Per la produzione serve prima l'approvazione.
- Credenziali di sola lettura per `plan` e deriva, di scrittura solo per `apply`. Le configura l'utente o la pipeline: non chiederle, non leggerle.
- Nessuna risorsa creata o corretta a mano. Una correzione d'emergenza si riporta nel codice lo stesso giorno.

## 2. Moduli e ambienti

- Un ambiente è una cartella con il suo stato; gli ambienti chiamano gli stessi moduli con valori diversi. I workspace condividono backend e permessi: non separano la produzione.
- Un modulo nasce al secondo uso reale. Non avvolgere una sola risorsa per ripeterne gli argomenti.
- `for_each` con chiavi stabili, non `count` su un elenco: togliere il primo elemento con `count` fa ricreare tutti gli altri.
- Rinominare o spostare una risorsa senza `moved` la distrugge e la ricrea. Per smettere di gestirla senza eliminarla c'è `removed` con `destroy = false` (Terraform 1.7).
- Dati che non si devono perdere: `prevent_destroy` **e** la protezione dalla cancellazione del provider. La prima non vale più se si toglie il blocco dal codice.

Sbagliato: rinominare `aws_db_instance.db` in `aws_db_instance.ordini` e basta. Giusto, nello stesso commit:

```hcl
moved {
  from = aws_db_instance.db
  to   = aws_db_instance.ordini
}
```

## 3. Stato, etichette, segreti

- Stato remoto, cifrato, con blocco e versioni precedenti, uno per ambiente. Mai nel repository: `*.tfstate*` e `.terraform/` in `.gitignore`. `.terraform.lock.hcl` invece va versionato.
- Etichette su ogni risorsa: `app` (progetto), `environment`, `owner` (responsabile), `cost-center` (costo), `managed-by`. Una volta sola nel provider, dove si può.
- Le variabili sensibili hanno `sensitive = true` e nessun valore predefinito. `sensitive` nasconde il valore a schermo, **non** nello stato né nel file di piano: preferisci un segreto generato e tenuto dal gestore dei segreti.
- I valori per ambiente stanno in `*.auto.tfvars` della cartella: gli script non accettano `-var` né `-var-file`.

## 4. Controllare e leggere il piano

Nell'ordine, fermandoti al primo errore vero:

1. `iac-structure-check.py` (skill `iac-architecture`): struttura, versioni, stato, etichette, segreti scritti.
2. `terraform-run.py validate`.
3. `cicd-lint.py` (skill `review-cicd`): tflint e checkov. Un problema critico di checkov si corregge; un falso allarme si spiega nel report, non si zittisce nel file.
4. `terraform-run.py plan --save`.
5. `iam-lint.py` (skill `cloud-platform`), se il piano crea o cambia permessi (sotto, "Politiche nel piano").
6. La cartella modificata passa a `CloudCostFinOps`, tramite il manager, per la variazione di costo.

Che cosa guardare nel piano:

| Nel piano | Che cosa fai |
|---|---|
| `PLAN_DESTROYS_RESOURCES`, sostituzione | trova l'attributo che la forza (comando sotto). Con dati o indirizzi pubblici è una perdita: `moved`, `create_before_destroy` o migrazione |
| `PLAN_DESTROYS_RESOURCES`, distruzione | era voluta? Per ognuna scrivi nel report motivo e recupero. Una sola non spiegata ferma il lavoro |
| `delete_because_no_resource_config` | il blocco non c'è più nel codice: spesso una rinomina senza `moved` |
| Decine di `create` in un ambiente esistente | stato o workspace sbagliato, non risorse nuove: fermati |
| Modifiche che non hai scritto | deriva: vedi §6 |

Non serve segnalare: `move` senza altre modifiche, `read` di fonti dati, sostituzione di una risorsa senza stato (una versione di funzione, un modello di avvio) con `create_before_destroy`.

`terraform show` stampa anche valori in chiaro: `sensitive` non si propaga agli attributi che il provider calcola da quel valore. Per questo leggi il piano salvato con un filtro che tiene risorse e nomi degli attributi che forzano la sostituzione, senza i valori:

```
terraform -chdir=<cartella dell'ambiente> show -no-color "<percorso assoluto del piano>" | sed -nE '/^  # /p; s/^([^=]+)=.*# forces replacement.*/\1(forza la sostituzione)/p'
```

Non tutti i provider segnano l'attributo. Se serve il piano intero, lo legge l'utente nel suo terminale: non copiarlo nel report.

## 5. Piano approvato e applicazione

Il sì vale per **quel** piano: l'impronta del file è nella riga da approvare.

1. Lettura della produzione: serve un'`action` con la riga `terraform plan: <ambiente> <cartella>`, che lo script stampa in `PLAN_NEEDS_APPROVAL`. La stessa approvazione vale per piano e deriva di quell'ambiente finché non finisce in un commit.
2. `terraform-run.py plan --env <ambiente> --approval <APR> --save` conserva il piano e restituisce `plan.path`, `plan.sha256` e, se l'ambiente è la produzione, `plan.apply_line`.
3. Consegna al manager riepilogo, distruzioni spiegate, costo e `apply_line`, da copiare identica in una **seconda** `action`.
4. Prima di ogni `apply`, anche in staging, controlla a mano che backend, chiave dello stato e account siano quelli dell'ambiente: gli script riconoscono solo i casi evidenti. Con l'avviso `BACKEND_NOT_COMPARED` questo controllo è **obbligatorio** e il suo esito va scritto nel report: lo stato della produzione non è stato confrontato, e potrebbe essere lo stesso. Non copiare i valori del backend nel report.
5. Dopo la risposta, controlla l'impronta (`sha256sum "<piano>"`), poi la riga, subito prima di applicare: `--once` segna il sì come usato, e un secondo tentativo vuole piano e sì nuovi. Se uno dei due non torna, non applicare.

```
python "${CLAUDE_PLUGIN_ROOT}/skills/user-checkpoint/scripts/approval.py" --root "${CLAUDE_PROJECT_DIR}" check --id <APR> --line "<plan.apply_line>" --once
```

```
terraform -chdir=<cartella dell'ambiente> apply -input=false "<percorso assoluto del piano>"
```

- Se Terraform rifiuta il piano perché lo stato è cambiato ("Saved plan is stale"), servono piano e approvazione nuovi. Non aggirarlo.
- Se `apply` si interrompe a metà, lo stato contiene ciò che è stato creato: rifai `plan`, non cancellare nulla a mano e non togliere il blocco senza sapere di chi è.
- Il file di piano contiene segreti in chiaro. Sta in `.team-memory/stato/terraform/`, che git ignora, con permessi per il solo utente su Linux e macOS; su Windows valgono quelli ereditati dalla cartella del progetto, quindi non usare una cartella condivisa. In ogni caso eliminalo dopo l'applicazione o il rifiuto.
- Se il progetto ha una pipeline che applica, il piano approvato deve essere quello della pipeline: non applicare due volte.

## 6. Derive

- `drift.py` confronta lo **stato** con le risorse reali. Non vede le risorse create a mano e mai importate, né il codice non ancora applicato: per quello c'è `plan`.
- Per ogni `DRIFT_DETECTED` si sceglie: riportare la modifica nel codice, o annullarla con un `apply` approvato. Chi l'ha fatta e perché si chiede prima: può essere la correzione di un incidente.
- Un valore cambiato dalla piattaforma (numero di repliche con la scalabilità automatica) va in `ignore_changes`, solo per quell'attributo e con un commento. Mai `ignore_changes = all`.
- `STATE_EMPTY` non è "nessuna deriva": di solito backend o workspace sono un altro.

## Script

In `project.yaml` ogni ambiente ha la sua cartella; i nomi sono quelli di `environments`:

```yaml
checks:
  terraform: {staging: infra/ambienti/staging, production: infra/ambienti/produzione}
```

```
python "${CLAUDE_PLUGIN_ROOT}/skills/infrastructure-as-code/scripts/terraform-run.py" --root "${CLAUDE_PROJECT_DIR}" validate --env <ambiente> [--allow-download]
```

```
python "${CLAUDE_PLUGIN_ROOT}/skills/infrastructure-as-code/scripts/terraform-run.py" --root "${CLAUDE_PROJECT_DIR}" plan --env <ambiente> [--approval <APR>] [--save]
```

```
python "${CLAUDE_PLUGIN_ROOT}/skills/infrastructure-as-code/scripts/drift.py" --root "${CLAUDE_PROJECT_DIR}" --env <ambiente> [--approval <APR>]
```

| Comando | Cosa fa | Codici |
|---|---|---|
| `terraform-run.py validate` | `init -backend=false` in una cartella dati temporanea, poi `validate`; non legge lo stato | `VALIDATE_ERROR` (`fail`); `TOOL_WARNINGS` (avviso) |
| `terraform-run.py plan` | piano in sola lettura, senza blocco; `changes` conta le azioni | `PLAN_DESTROYS_RESOURCES` (avviso forte, uno per risorsa: l'esito resta `pass`); `PLAN_NOT_READ` (`not_run`: evento o conteggio non riconosciuto, o troppe distruzioni); `FOLDER_NOT_IGNORED` (`fail`, con `--save`) |
| `drift.py` | `plan -refresh-only`: uscita 0 nessuna deriva, 2 deriva, 1 errore | `DRIFT_DETECTED` (`fail`); `STATE_EMPTY` (`not_run`) |
| `plan` e `drift.py` | backend remoto, con una produzione mai inizializzata qui o non identificabile | `BACKEND_NOT_COMPARED` (avviso, non blocca) |
| `plan` e `drift.py` | produzione, o ambiente in cui non si può escludere | `PLAN_NEEDS_APPROVAL`, `APPROVAL_NOT_FOUND`, `APPROVAL_PENDING`, `APPROVAL_NEGATIVE`, `APPROVAL_COMMITTED` (`fail`) |
| tutti | | `PROVIDER_UNAVAILABLE`, `TOOL_NOT_INSTALLED`, `NO_CHECKS_CONFIGURED`, `NO_FILES` (`not_run`); `TOOL_ERROR`, `TOOL_TIMEOUT`, `CONFIG_INVALID`, `ARGS_INVALID` (`error`); `PATH_NOT_FOUND`, `INPUT_OUTSIDE_ROOT`, `INPUT_UNREADABLE` (`fail`) |

- **`validate`** avvia i provider per leggerne gli schemi, ma non legge lo stato: per questo non chiede l'approvazione, nemmeno per la produzione.
- **Rete.** `validate` senza `--allow-download` usa solo i provider già in `.terraform/providers` dell'ambiente. `--allow-download` li scarica in una cartella temporanea e vuole il sì dell'utente alla rete. `plan` e `drift.py` contattano backend e cloud.
- **`init`.** `plan` e `drift.py` non lo eseguono: `PROVIDER_UNAVAILABLE` vuol dire che manca. Con il sì alla rete: `terraform -chdir=<cartella> init -input=false -lockfile=readonly`.
- **Produzione.** Serve l'approvazione, e il messaggio ne dice il motivo, se: il nome dell'ambiente non dice che è di prova (`dev`, `test`, `qa`, `staging`, `preview`, `local`, `collaudo`, `pre-prod` e simili; gli altri si dichiarano in `release.non_production`); una cartella del percorso contiene `prod`, `prd` o `live`; l'ambiente ha lo stesso indirizzo della produzione, o non è locale e `environments.production` manca; il workspace non è `default` né si chiama come l'ambiente; il backend non è identificabile o ha un nome da produzione; lo stato locale, risolti i collegamenti, non sta nella cartella dell'ambiente.
- **Backend.** Si legge quello che `init` ha salvato in `.terraform/terraform.tfstate`. Lo stato è identificato da questi campi e dal workspace: `s3` bucket e key; `gcs` bucket e prefix; `azurerm` storage account, container e key; `http` address. Stessa identità, o stessa cartella, in due ambienti inizializzati dà `CONFIG_INVALID`.
- **Backend che chiedono sempre l'approvazione.** Tutti gli altri tipi (`remote`, HCP Terraform, `consul`, `pg`...) e quelli con un campo non salvato, per esempio `address` preso da `TF_HTTP_ADDRESS` o `prefix` assente: scrivi il campo nella configurazione. Non rinominare nulla per evitare la richiesta.
- **Che cosa non si vede.** `terraform_remote_state` che legge lo stato di un altro ambiente non viene segnalato: cercalo nel codice. Nemmeno l'account delle credenziali: resta il controllo a mano del §5.
- **Errori.** Riporta titolo e posizione, non il dettaglio, che può contenere valori. Gli indirizzi nei titoli diventano `<indirizzo>`; se non si legge lo stato il messaggio è fisso. Per leggerlo esegui il comando a mano e non copiarlo nel report.
- `TF_CLI_ARGS*`, `TF_LOG*` e `TF_DATA_DIR` dell'ambiente si ignorano: `init` va fatto nella cartella `.terraform/` predefinita. `TF_VAR_*` e `TF_WORKSPACE` valgono. Il workspace controllato è quello passato a Terraform; se non è leggibile o ha un nome non valido il comando non parte nemmeno con l'approvazione: sceglilo di nuovo con `terraform workspace select`.
- **Limiti.** Oltre 2 MiB di uscita di Terraform l'esito è `error`; oltre 1000 rilievi, avvisi compresi, l'elenco non contiene tutte le distruzioni, quindi `PLAN_NOT_READ` e nessun piano salvato. In entrambi i casi dividi l'ambiente in strati. Ogni comando ha al massimo 900 secondi (`AVT_CHECK_TIMEOUT_S`).
- **OpenTofu**: `tools.terraform: [tofu]`. Pulumi, Bicep e CloudFormation non sono coperti: usa l'anteprima dello strumento e dichiara il controllo `not_run`.

**Politiche nel piano.** `iam-lint.py` legge il piano in JSON, che contiene ogni valore in chiaro. Scrivilo solo nella cartella ignorata ed eliminalo subito dopo:

```
mkdir -p .team-memory/stato/terraform/json
terraform -chdir=<cartella dell'ambiente> show -json "<percorso assoluto del piano>" > .team-memory/stato/terraform/json/piano.json
```

Se uno script manca o dà `not_run`, dichiaralo nel report: il controllo non è eseguito e non è un successo.
