# Azure Pipelines

Da leggere solo se il progetto usa Azure Pipelines. Se `project.yaml` o il brief della wave dicono altro, vincono loro.

## Modello

```yaml
trigger:
  branches: {include: [main]}
pool: {vmImage: ubuntu-24.04}
stages:
  - stage: verifica
    jobs:
      - job: verifica
        timeoutInMinutes: 15
        steps:
          - script: make lint test-unit
  - stage: integrazione
    jobs:
      - job: integrazione
        timeoutInMinutes: 45
        steps:
          - script: make test-all security-scan
  - stage: pacchetto
    condition: and(succeeded(), eq(variables['Build.SourceBranch'], 'refs/heads/main'))
    jobs:
      - job: pacchetto
        steps:
          - script: make image push-image
            env: {REGISTRY_TOKEN: $(REGISTRY_TOKEN)}
  - stage: staging
    jobs:
      - deployment: staging
        environment: staging
        strategy:
          runOnce:
            deploy:
              steps:
                - checkout: self
                - script: ./scripts/deploy.sh staging "$(Build.SourceVersion)"
  - stage: produzione
    jobs:
      - job: approvazione
        pool: server
        timeoutInMinutes: 1440
        steps:
          - task: ManualValidation@1
            inputs: {notifyUsers: "", instructions: "Versione e piano di rollback", onTimeout: reject}
      - deployment: produzione
        dependsOn: approvazione
        environment: production
        strategy:
          runOnce:
            deploy:
              steps:
                - checkout: self
                - script: ./scripts/deploy.sh production "$(Build.SourceVersion)"
```

Una PR su Azure Repos si aggancia con una regola del ramo (*build validation*), non con `pr:` nel file.

La voce per `project.yaml`, da far confermare all'utente:

```yaml
checks:
  pipelines:
    azure-pipelines.yml:
      production: [produzione/produzione]
      other: [verifica/verifica, integrazione/integrazione, pacchetto/pacchetto, staging/staging, produzione/approvazione]
```

## Approvazione

- La sola forma che lo script accetta è quella del modello: un lavoro `pool: server` con il solo compito `ManualValidation@1` e `onTimeout: reject`, e il rilascio che lo cita in `dependsOn`, nella stessa fase. La convalida serve a **un** rilascio e nessuno dei due ha una `condition`: `always()` salterebbe il rifiuto.
- `onTimeout: resume` fa partire il rilascio quando nessuno risponde: non è un'approvazione.
- I lavori della stessa fase partono insieme: senza `dependsOn` la convalida non ferma nulla. Una convalida in un'altra fase dà `APPROVAL_NOT_VERIFIABLE`.
- Un'approvazione su `environment: production` si imposta in *Pipelines > Environments > Approvals and checks*. Nel file c'è solo il nome: senza la convalida lo script dà `APPROVAL_NOT_VERIFIABLE`. Vale solo per i lavori `deployment`: un `job` normale non la incontra.
- Il nome di un lavoro in `checks.pipelines` è `fase/lavoro`; senza fasi, il solo lavoro; con i soli `steps`, `steps`. Un `template` si classifica con il suo percorso, `${{ parameters.x }}` e una chiave `${{ if }}` nella radice con il loro testo, una fase senza lavori con il suo nome.

## Segreti e limiti

- I segreti stanno in un gruppo di variabili collegato a Key Vault (`- group: nome`) o nelle variabili segrete della pipeline. Una variabile segreta non arriva da sola allo script: va passata in `env:` come `$(NOME)`.
- Per Azure usa una connessione con identità federata (*workload identity federation*).
- `template:`, `extends:` ed `${{ if }}` non si espandono qui: lo script lo dichiara.
- Cache: `Cache@2` con chiave `npm | "$(Agent.OS)" | package-lock.json`.
