# Azure

Da leggere solo se il progetto usa Azure. Prima di usarlo controlla `project.yaml` e il brief delle buone pratiche della wave: se dicono altro, vincono loro.

## Permessi

- L'applicazione usa un'**identità gestita**: nessuna credenziale da custodire. Quella assegnata dall'utente si riusa tra risorse e sopravvive alla loro sostituzione.
- Ruoli predefiniti della funzione svolta (per esempio `Storage Blob Data Reader`), non `Contributor` o `Owner`. Al massimo tre proprietari per sottoscrizione.
- Ambito più stretto possibile: risorsa, poi gruppo di risorse. Assegna i ruoli delle persone a gruppi, e quelli privilegiati a tempo con Privileged Identity Management.
- `Actions` riguarda la gestione della risorsa, `DataActions` i dati contenuti: un ruolo che gestisce un account di archiviazione non dovrebbe per questo leggere i blob.
- `NotActions` **non è un divieto**: toglie azioni a quel ruolo, ma un altro ruolo può concederle.
- Nei ruoli personalizzati elenca le azioni: `Microsoft.Compute/*` comprende anche quelle future.

Sbagliato: `"Actions": ["*"], "NotActions": ["Microsoft.Authorization/*/Write"]`.

Giusto:

```json
{"Name": "Riavvio macchine ordini", "IsCustom": true,
 "Description": "Legge e riavvia le macchine virtuali",
 "Actions": ["Microsoft.Compute/virtualMachines/read",
             "Microsoft.Compute/virtualMachines/restart/action"],
 "NotActions": [], "DataActions": [], "NotDataActions": [],
 "AssignableScopes": ["/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/ordini-prod"]}
```

I ruoli da controllare si esportano con `az role definition list --custom-role-only true --output json`, le assegnazioni con `az role assignment list --all --output json`: sono letture.

## Codice

`DefaultAzureCredential` prova più credenziali in sequenza ed è comodo in sviluppo. In produzione usa quella precisa (`ManagedIdentityCredential`): un errore si vede subito e non si finisce su un'identità inattesa.

## Servizi

- **Sottoscrizioni**: una per ambiente, sotto gruppi di gestione con Azure Policy.
- **Archiviazione**: disattiva l'accesso anonimo ai blob e quello con la chiave dell'account; usa Entra ID. Per condividere un file, una firma di accesso delegata dall'utente con scadenza breve. `iam-lint.py` non vede l'accesso anonimo: sta nella configurazione dell'account.
- **Functions**: consegna almeno una volta dalle code, quindi idempotenza.
- **Service Bus**: conferma il messaggio dopo il lavoro; rinnova il blocco se il lavoro è lungo; controlla la coda dei messaggi non recapitabili.
- **Cosmos DB**: la chiave di partizione si sceglie dalle query e cambiarla vuol dire spostare i dati.
- **Segreti**: Key Vault con il modello di permessi RBAC; le app li leggono con l'identità gestita.
