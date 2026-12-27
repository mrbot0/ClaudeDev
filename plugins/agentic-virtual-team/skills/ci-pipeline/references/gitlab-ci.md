# GitLab CI

Da leggere solo se il progetto usa GitLab CI. Se `project.yaml` o il brief della wave dicono altro, vincono loro.

## Modello

```yaml
stages: [verifica, integrazione, pacchetto, staging, produzione]
workflow:
  rules:
    - if: $CI_PIPELINE_SOURCE == "merge_request_event"
    - if: $CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH
default:
  image: registry.example.com/ci/base:1.4.2
  interruptible: true
  timeout: 30 minutes
verifica:
  stage: verifica
  script: [make lint test-unit]
integrazione:
  stage: integrazione
  script: [make test-all security-scan]
pacchetto:
  stage: pacchetto
  script: [make image push-image]
  rules:
    - if: $CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH
staging:
  stage: staging
  script: [./scripts/deploy.sh staging "$CI_COMMIT_SHA"]
  environment: {name: staging}
  interruptible: false
  resource_group: staging
  rules:
    - if: $CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH
produzione:
  stage: produzione
  script: [./scripts/deploy.sh production "$CI_COMMIT_SHA"]
  environment: {name: production}
  interruptible: false
  resource_group: production
  rules:
    - if: $CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH
      when: manual
```

La voce per `project.yaml`, da far confermare all'utente:

```yaml
checks:
  pipelines:
    .gitlab-ci.yml:
      production: [produzione]
      other: [verifica, integrazione, pacchetto, staging]
```

## Approvazione

- Lo script accetta due forme, scritte sul lavoro di produzione: `rules` con **una** regola che ha solo `if` e `when: manual` (il modello), oppure `when: manual` senza `rules`, da solo o con `allow_failure: false`. In tutte e due il lavoro parte solo quando qualcuno lo avvia.
- Tutto ciò che può cambiarle dà `APPROVAL_NOT_VERIFIABLE`: più regole, `never`, `only`, `except`, ogni altro `allow_failure`, `extends`, `!reference`, un `include` nel file. Una regola in più senza `when` riparte da `on_success` e apre la strada; `extends` e `include` possono cambiare il lavoro da un altro punto.
- `allow_failure` predefinito cambia con la forma: con `when: manual` fuori da `rules` vale `true`, quindi la pipeline **non si ferma** e risulta riuscita anche senza il clic; dentro `rules` vale `false`, e le fasi dopo aspettano. Il rilascio aspetta il clic in tutti e due i casi. Se qualcosa deve venire dopo il rilascio, usa la forma con `rules` o aggiungi `allow_failure: false` a `when: manual`.
- Un lavoro che chiude un ambiente (`action: stop`, o citato da un `on_stop`) dà `APPROVAL_NOT_VERIFIABLE` anche con `when: manual`: con `auto_stop_in` GitLab lo avvia da solo alla scadenza. Per la produzione non usare `auto_stop_in`.
- Un lavoro di approvazione separato non basta: può valere per un altro rilascio, essere facoltativo o mancare quando il rilascio c'è.
- Un ambiente protetto con approvazioni si imposta nella piattaforma e dipende dal piano: si aggiunge a `when: manual`, non lo sostituisce. Decide anche chi può premere il tasto.
- Se il file usa `include`, classifica anche la voce `include`: i lavori degli altri file non si vedono.

## Segreti e limiti

- Le variabili dei segreti si impostano come protette e mascherate: una variabile protetta arriva solo ai rami e ai tag protetti. In `variables:` del file non va mai un segreto.
- Per il cloud e per un deposito esterno usa `id_tokens:` e `secrets:`, non chiavi a lunga durata.
- `include:` ed `extends:` verso altri file non si vedono da qui: lo script lo dichiara. Fissa `include: project` a un `ref` che è un tag o un commit.
- Cache: `cache.key.files` con il lockfile; `policy: pull` nei lavori che leggono soltanto. La cache non è un artefatto: ciò che serve al lavoro dopo va in `artifacts`.
- `rules` non si usa insieme a `only` o `except`.
