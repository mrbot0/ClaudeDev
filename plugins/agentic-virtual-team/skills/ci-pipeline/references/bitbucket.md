# Bitbucket Pipelines

Da leggere solo se il progetto usa Bitbucket Pipelines. Se `project.yaml` o il brief della wave dicono altro, vincono loro.

## Modello

```yaml
image: registry.example.com/ci/base:1.4.2
definitions:
  steps:
    - step: &verifica
        name: verifica
        max-time: 15
        script: [make lint test-unit]
    - step: &integrazione
        name: integrazione
        max-time: 45
        script: [make test-all security-scan]
pipelines:
  pull-requests:
    "**":
      - step: *verifica
      - step: *integrazione
  branches:
    main:
      - step: *verifica
      - step: *integrazione
      - step:
          name: pacchetto
          script: [make image push-image]
      - step:
          name: staging
          deployment: staging
          script: ['./scripts/deploy.sh staging "$BITBUCKET_COMMIT"']
      - step:
          name: produzione
          deployment: production
          trigger: manual
          script: ['./scripts/deploy.sh production "$BITBUCKET_COMMIT"']
```

La voce per `project.yaml`, da far confermare all'utente:

```yaml
checks:
  pipelines:
    bitbucket-pipelines.yml:
      production: [branches/main/produzione]
      other:
        - pull-requests/**/verifica
        - pull-requests/**/integrazione
        - branches/main/verifica
        - branches/main/integrazione
        - branches/main/pacchetto
        - branches/main/staging
```

## Approvazione

- La sola forma che lo script accetta è quella del modello: `trigger: manual` sul passo di produzione, senza `condition` e fuori da `stage` e `parallel`. Il primo passo di una pipeline non può essere manuale.
- Un passo manuale prima, o su tutta la `stage`, dà `APPROVAL_NOT_VERIFIABLE`: può valere per un altro rilascio.
- Il nome di un passo in `checks.pipelines` è `pipeline/passo` (`branches/main/produzione`); senza `name`, la posizione (`default/2.1`).
- Una pipeline `custom` senza un passo manuale parte a mano ma anche da una pianificazione o dall'API: lo script dà `APPROVAL_NOT_VERIFIABLE`. Metti il rilascio in una pipeline con un passo manuale, oppure documenta chi può avviarla.
- Chi può rilasciare in produzione si limita nelle impostazioni dell'ambiente (*Deployments*), secondo il piano.

## Segreti e limiti

- I segreti sono variabili protette (*Secured*) del repository o dell'ambiente di rilascio: quelle dell'ambiente arrivano solo ai passi con quel `deployment`.
- Per il cloud usa OpenID Connect (`oidc: true` sul passo), non chiavi a lunga durata.
- Una `pipe:` si fissa a una versione completa.
- Cache: quella predefinita (`caches: [node]`) non guarda il lockfile; definisci una cache con `key.files`.
- `parallel` accetta `fail-fast`. Per una matrice si ripete il passo con un'àncora YAML.
