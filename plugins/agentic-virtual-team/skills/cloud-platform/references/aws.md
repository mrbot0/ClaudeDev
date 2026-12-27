# AWS

Da leggere solo se il progetto usa AWS. Prima di usarlo controlla `project.yaml` e il brief delle buone pratiche della wave: se dicono altro, vincono loro.

## Permessi

- Un ruolo per ogni funzione o servizio (ruolo di esecuzione di Lambda, ruolo del task ECS). Niente utenti IAM con chiavi per le applicazioni; le persone entrano con IAM Identity Center e MFA.
- `Action`, `Resource` ed `Effect` espliciti. `NotAction` con `Allow` concede tutto il resto, comprese le azioni future; `NotPrincipal` si usa solo con `Deny`.
- `s3:ListBucket` si applica al bucket, `s3:GetObject` agli oggetti: sono due risorse diverse.
- `iam:PassRole` sempre sul ruolo preciso: con `*` chi distribuisce può dare a una funzione qualunque ruolo dell'account.
- `Principal: "*"` e `{"AWS": "*"}` sono la stessa cosa: chiunque.
- Le politiche si validano anche con IAM Access Analyzer, che trova pure le azioni concesse e mai usate.

```json
{"Version": "2012-10-17", "Statement": [
  {"Effect": "Allow", "Action": "s3:ListBucket", "Resource": "arn:aws:s3:::ordini-prod"},
  {"Effect": "Allow", "Action": ["s3:GetObject", "s3:PutObject"],
   "Resource": "arn:aws:s3:::ordini-prod/esportazioni/*"}]}
```

## CI senza chiavi

Un ruolo assunto da GitHub Actions deve limitare sia `aud` sia `sub`. Senza `sub` può assumerlo il flusso di qualunque repository.

```json
{"Effect": "Allow", "Action": "sts:AssumeRoleWithWebIdentity",
 "Principal": {"Federated": "arn:aws:iam::123456789012:oidc-provider/token.actions.githubusercontent.com"},
 "Condition": {"StringEquals": {
   "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
   "token.actions.githubusercontent.com:sub": "repo:acme/ordini:ref:refs/heads/main"}}}
```

Il formato di `sub` dipende dalle impostazioni del repository e dall'uso degli ambienti: leggi quello vero prima di scrivere la condizione.

## Servizi

- **Account**: uno per ambiente in AWS Organizations. I limiti comuni stanno nelle politiche dell'organizzazione.
- **S3**: i bucket nuovi negano l'accesso pubblico; non togliere Block Public Access. Per condividere un file usa un URL firmato con scadenza breve o CloudFront.
- **Lambda**: consegna almeno una volta con SQS e con gli eventi asincroni, quindi idempotenza. Il tempo di visibilità della coda deve superare quello della funzione. Restituisci gli elementi falliti di un lotto (`ReportBatchItemFailures`) invece di far ripetere tutto il lotto.
- **DynamoDB**: la chiave di partizione viene dalle query, non dall'entità. `Scan` in una richiesta utente è un errore di disegno.
- **Rete**: database in sottoreti private. Gli endpoint VPC evitano di pagare il NAT per S3 e DynamoDB.
- **Segreti**: Secrets Manager, letti all'avvio e tenuti in memoria per un tempo limitato, così la rotazione funziona.
