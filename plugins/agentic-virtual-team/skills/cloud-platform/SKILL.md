---
name: cloud-platform
description: Cloud method of the Agentic Virtual Team for AWS, GCP and Azure - managed service choice with alternatives and costs, least-privilege IAM, separate environments, mandatory tags and local emulators - with per-provider references, an IAM policy linter, a table of equivalent services and an infracost adapter.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# cloud-platform

## Quando usare questa skill

Quando scegli servizi cloud in fase di architettura, scrivi codice che usa gli SDK o funzioni serverless, o rivedi permessi e costi dell'infrastruttura. La precarica `CloudPlatformEngineer`. L'infrastruttura come codice la scrive `InfrastructureProvisioning`: qui ci sono le scelte, i permessi e il codice.

## Scegliere un servizio

1. Parti dai requisiti: carico, latenza, disponibilità, dati, area geografica, competenze del gruppo, spesa ammessa. Un numero che manca si chiede, non si inventa.
2. Confronta almeno due alternative, compresa la più semplice. Per ognuna: costo stimato, limiti, chi la gestisce, quanto costa cambiarla.
3. Preferisci il servizio gestito e senza server da mantenere, se il carico lo permette.
4. Verifica quote, limiti e disponibilità nell'area sulla documentazione del provider: cambiano spesso. Se non hai strumenti per leggerla, chiedi la verifica tramite il manager e scrivi "da verificare" accanto al dato.

Principi da controllare in ogni scelta (well-architected):

| Principio | Domanda |
|---|---|
| Affidabilità | Che cosa succede se cade una zona? Il ripristino è stato provato? |
| Sicurezza | Chi può leggere questi dati? Che cosa è esposto a Internet? |
| Prestazioni | Dove si scala, e qual è il primo limite che si raggiunge? |
| Costi | Che cosa si paga a vuoto? Traffico in uscita, log e NAT sono contati? |
| Gestione | Quale metrica avvisa prima dell'utente? |

## Equivalenti

La tabella è `references/servizi.yaml` (calcolo, contenitori, serverless, archiviazione, database, code, eventi, identità, segreti, monitoraggio e altro); la legge `service-map.py`. Equivalente vuol dire stesso compito, non stesse garanzie: ordine e consegna dei messaggi, coerenza, limiti e prezzi si verificano uno per uno.

## IAM a privilegio minimo

- Ogni applicazione ha la sua identità, con le sole azioni che usa sulle sole risorse che usa.
- Credenziali temporanee: ruolo, account di servizio o identità gestita legati al carico. Mai chiavi a lunga durata nel codice, nelle immagini o nella CI: la CI usa la federazione OIDC, limitata al repository e al ramo.
- Mai `*` nelle azioni. `*` nelle risorse solo se l'azione non accetta una risorsa precisa: si isola in una voce sua, con il motivo.
- L'accesso pubblico si nega a livello di account o organizzazione e si apre in un punto solo, dichiarato.
- Chi distribuisce e chi esegue hanno ruoli diversi. L'applicazione non può modificare i propri permessi.

Sbagliato: `"Action": "s3:*", "Resource": "*"`.

Giusto: `"Action": ["s3:GetObject", "s3:PutObject"], "Resource": "arn:aws:s3:::ordini-prod/esportazioni/*"`.

## Ambienti ed etichette

- Un account, progetto o sottoscrizione per ambiente. La produzione non condivide credenziali, reti o segreti con gli altri.
- Etichette obbligatorie su ogni risorsa: `app`, `environment`, `owner`, `cost-center`, `managed-by`. Mai dati personali o segreti nelle etichette.
- Un avviso di spesa per ambiente, dal primo giorno.
- Verso gli account reali lavori in sola lettura, salvo un ambiente di sviluppo dedicato. Nessuna risorsa creata a mano.

## Codice che usa il cloud

- Client creato una volta e riusato, regione dalla configurazione, credenziali dalla catena predefinita dell'SDK.
- Tempo massimo esplicito e nuovi tentativi con attesa crescente e casuale; prima verifica quelli già fatti dall'SDK.
- Una funzione o un consumatore può ricevere due volte lo stesso evento: rendilo idempotente con una chiave salvata.
- Ogni coda ha una coda degli scarti e un avviso quando non è vuota.

Sbagliato: `boto3.client("s3", aws_access_key_id="...")`. Giusto: `boto3.client("s3")` con il ruolo del carico.

## Emulatori

I test usano un emulatore o l'ambiente di sviluppo dedicato, mai la produzione. L'emulatore ha credenziali finte e il suo indirizzo arriva dalla configurazione del test.

| Provider | Emulatori |
|---|---|
| AWS | DynamoDB local, AWS SAM CLI (Lambda), LocalStack (può chiedere un account e un token) |
| GCP | `gcloud emulators`: Firestore, Datastore, Bigtable, Pub/Sub, Spanner |
| Azure | Azurite (Storage), emulatori di Cosmos DB e di Service Bus, Azure Functions Core Tools |

Un emulatore non prova permessi, quote, latenza né ogni dettaglio del servizio: ciò che resta da provare va nel report.

## Script

```
python "${CLAUDE_PLUGIN_ROOT}/skills/cloud-platform/scripts/iam-lint.py" --root "${CLAUDE_PROJECT_DIR}" --policies <cartella> --provider <aws|gcp|azure>
```

```
python "${CLAUDE_PLUGIN_ROOT}/skills/cloud-platform/scripts/service-map.py" --root "${CLAUDE_PROJECT_DIR}" --service <nome> --from <provider> --to <provider>
```

```
python "${CLAUDE_PLUGIN_ROOT}/skills/cloud-platform/scripts/infracost-adapter.py" --root "${CLAUDE_PROJECT_DIR}" --path <cartella>
```

| Comando | Cosa fa | Codici |
|---|---|---|
| `iam-lint.py --policies C --provider P` | cerca permessi troppo ampi in file JSON e YAML | `WILDCARD_ACTION`, `WILDCARD_RESOURCE`, `PUBLIC_ACCESS` (`fail`, avviso nei casi meno gravi), `POLICY_UNRECOGNIZED`, `PATH_NOT_FOUND`, `INPUT_OUTSIDE_ROOT`, `INPUT_TOO_LARGE` (`fail`); `PRIVILEGE_ESCALATION`, `POLICY_NOT_CHECKED` (avviso); `NO_FILES`, `POLICY_EMPTY`, `FILE_SKIPPED` (avviso, `not_run`) |
| `service-map.py --service S --from P --to P` | servizi equivalenti dalla tabella | `NO_EQUIVALENT` (avviso); `SERVICE_UNKNOWN` (avviso, `not_run`: cerca nella documentazione) |
| `infracost-adapter.py --path C` | stima mensile del costo | `COST_ESTIMATE` (dati); `FILE_SKIPPED` (avviso); `COST_INCOMPLETE`, `TOOL_NOT_INSTALLED`, `TOOL_NOT_CONFIGURED`, `NO_FILES` (avviso, `not_run`); `TOOL_ERROR`, `TOOL_TIMEOUT`, `CONFIG_INVALID` (`error`) |

**`iam-lint.py`**
- Formati, in JSON o YAML: politiche AWS, modelli CloudFormation e SAM, piani Terraform (`terraform show -json <piano>`), politiche GCP con `bindings` o ruoli con `includedPermissions`, ruoli Azure e assegnazioni di ruolo. I file `.tf` e Bicep non si leggono: esporta il piano o la politica risolta.
- Ciò che non si riconosce non è mai un `pass`. Ogni testo che si decodifica come JSON si legge come il resto (`assume_role_policy` di Terraform). Poi, tutto ciò che ha un indizio di permesso (`Action`, `Effect`, `Principal`, `Statement`, membri, `roles/...`, un'azione come `iam:PassRole`, il nome di una politica da amministratore) e che lo script non sa leggere per intero dà `POLICY_UNRECOGNIZED`: per esempio una politica YAML dentro un testo o `{"roles/owner": [...]}`. Se il rilievo cade su un file che non contiene permessi, spostalo fuori dalla cartella e dillo nel report.
- Una fiducia OIDC senza una condizione stretta su `sub` è `PUBLIC_ACCESS`: errore se entra chiunque abbia un token del fornitore (nessun `sub`, `repo:*`), avviso se `sub` ha un carattere jolly dopo un nome (`repo:acme/*`). Per GitHub valgono come limite, con un avviso, solo `repository`, `repository_id`, `repository_owner`, `repository_owner_id` e `job_workflow_ref`, senza caratteri jolly nel proprietario. `actor`, `ref`, `environment` e le altre da sole restano un errore.
- `PRIVILEGE_ESCALATION` segnala i permessi più noti con cui ci si può dare altri permessi (`iam:AttachRolePolicy`, `roles/iam.serviceAccountTokenCreator`, `Microsoft.Authorization/roleAssignments/write`). L'elenco è breve: la sua assenza non prova che non ci siano altre strade, soprattutto combinando più permessi.
- `POLICY_NOT_CHECKED` dice che c'è qualcosa che lo script riconosce ma non giudica: politiche collegate per nome o per ARN, modelli di politica SAM, riferimenti a un ruolo definito altrove, risorse e destinatari calcolati da una funzione (`!GetAtt`, `!Sub`: di quest'ultima si giudica la parte fissa), criteri di accesso di Key Vault, ruoli Azure senza ambito. Controllalo tu e scrivilo nel report. Sono errori solo le politiche gestite da amministratore (`AdministratorAccess`, `PowerUserAccess`, `IAMFullAccess`).
- Nelle politiche di chiave KMS `Resource: "*"` è la chiave stessa e non si segnala; `kms:*` al solo proprietario dell'account, che è la voce predefinita, è un avviso, come le famiglie di azioni (`kms:Encrypt*`, `kms:Create*`) date a destinatari precisi dalla politica standard della console. `kms:*` a chiunque altro è un errore.
- Un carattere jolly dopo un nome preciso (`bucket/*`) è un avviso; al posto del nome è un errore. Un `Principal: "*"` resta un errore anche con una `Condition`: verificala e spiegalo nel report.
- Un'azione che accetta solo `Resource: "*"` dà comunque `fail`: riporta nel report l'azione e la pagina del provider che lo dice, o che è da verificare. Non cambiare la politica per nascondere il rilievo.
- Non vede i permessi effettivi (gruppi, eredità, limiti dell'organizzazione) né gli accessi pubblici aperti fuori da IAM: contenitori Azure anonimi, Cloud Run senza controllo del chiamante, ACL. Una funzione al posto di un'intera voce o di un'azione (`Fn::If`, `!Ref`) è un errore: serve la politica risolta. Un permesso scritto senza nessuno degli indizi elencati sopra non si vede.

**`infracost-adapter.py` invia dati a un servizio in rete**
- Infracost calcola i prezzi con un servizio di Infracost e chiede un account o una chiave. Al servizio arrivano i tipi delle risorse e i parametri che ne decidono il prezzo (tipo di istanza, dimensione del disco, regione) e dati sull'uso dello strumento; le versioni 2 mandano anche indirizzo del repository e nome del ramo, e scaricano i propri componenti.
- Per questo si esegue **solo se l'utente ha detto sì** a questo invio per il progetto. Senza un sì scritto nel brief o nei requisiti: `NEEDS_CONTEXT`, oppure stima a mano con il calcolatore del provider, dichiarandolo.
- L'accesso lo fa l'utente nel suo terminale (`infracost auth login`). Non chiedere la chiave, non leggerla, non scriverla in `project.yaml`. Lo script non la legge e non riporta il testo degli errori dello strumento, che potrebbe contenerla.
- Se qualche risorsa non ha un prezzo dà `COST_INCOMPLETE` e `not_run`: il riepilogo riporta l'importo parziale, che non è il costo totale. Lo stesso, senza importo, se non legge nessuna risorsa. Le risorse gratuite non contano come mancanti. Un file saltato (`FILE_SKIPPED`) può mancare dalla stima.
- La stima usa i prezzi di listino e non conosce i consumi (richieste, traffico) se non sono dichiarati: scrivi nel documento che cosa manca.

Se uno script manca o dà `not_run`, dichiaralo nel report: il controllo non è eseguito e non è un successo.

## Riferimenti

Carica solo quello del provider in uso, indicato da `stack.cloud` in `project.yaml`.

- `references/aws.md`
- `references/gcp.md`
- `references/azure.md`
