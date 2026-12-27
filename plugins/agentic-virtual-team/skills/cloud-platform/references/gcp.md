# GCP

Da leggere solo se il progetto usa Google Cloud. Prima di usarlo controlla `project.yaml` e il brief delle buone pratiche della wave: se dicono altro, vincono loro.

## Permessi

- Mai i ruoli di base (`roles/owner`, `roles/editor`, `roles/viewer`) in produzione: valgono per ogni servizio. Usa ruoli predefiniti, o personalizzati se sono troppo ampi.
- Assegna il ruolo sulla risorsa (bucket, coda, segreto), non sul progetto: i permessi del progetto si ereditano ovunque.
- Un account di servizio per applicazione. Quello predefinito di Compute Engine può avere `Editor`: non usarlo, e blocca l'assegnazione automatica con `constraints/iam.automaticIamGrantsForDefaultServiceAccounts`.
- Niente chiavi degli account di servizio. Fuori da Google Cloud (CI compresa) usa Workload Identity Federation, con una condizione che limita repository e ramo.
- `allUsers` è chiunque. `allAuthenticatedUsers` è chiunque abbia un account Google, non i colleghi.

Sbagliato:

```yaml
bindings:
  - role: roles/editor
    members: ["serviceAccount:ordini@acme-prod.iam.gserviceaccount.com"]
```

Giusto, sul solo bucket:

```yaml
bindings:
  - role: roles/storage.objectUser
    members: ["serviceAccount:ordini@acme-prod.iam.gserviceaccount.com"]
```

La politica da controllare si esporta con `gcloud projects get-iam-policy <progetto> --format=json`, o con il comando equivalente della risorsa: è una lettura.

## Servizi

- **Progetti**: uno per ambiente, in cartelle. I vincoli comuni stanno nelle politiche dell'organizzazione.
- **Cloud Run**: ascolta sulla porta di `PORT`. Il file system del contenitore è in memoria: i file consumano RAM e spariscono. Un servizio interno chiede l'autenticazione; un servizio pubblico è una scelta scritta nel documento. Attenzione: si può aprire anche togliendo il controllo IAM del chiamante, senza `allUsers`, e `iam-lint.py` non lo vede.
- **Pub/Sub**: consegna almeno una volta, quindi idempotenza. Conferma il messaggio dopo il lavoro, non prima. Argomento degli scarti con un numero massimo di tentativi.
- **Cloud SQL**: indirizzo privato, connessioni con il connettore o l'Auth Proxy. Con Cloud Run conta le connessioni: istanze massime per connessioni di ognuna.
- **Firestore**: le regole di sicurezza valgono per i client mobili e web; le librerie server le saltano e usano IAM. Mai regole di prova (`allow read, write: if true`) fuori dall'emulatore.
- **Cloud Storage**: accesso uniforme a livello di bucket e prevenzione dell'accesso pubblico attivi.
- **Segreti**: Secret Manager, con `roles/secretmanager.secretAccessor` sul singolo segreto.
