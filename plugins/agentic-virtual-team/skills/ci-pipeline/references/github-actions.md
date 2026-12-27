# GitHub Actions

Da leggere solo se il progetto usa GitHub Actions. Se `project.yaml` o il brief della wave dicono altro, vincono loro.

## Modello

```yaml
name: ci
on:
  push:
  pull_request:
permissions:
  contents: read
concurrency:
  group: ${{ github.workflow }}-${{ github.ref }}
  cancel-in-progress: ${{ github.event_name == 'pull_request' }}
jobs:
  verifica:
    runs-on: ubuntu-24.04
    timeout-minutes: 15
    steps:
      - uses: actions/checkout@<sha>  # v4
      - run: make lint test-unit
  integrazione:
    if: github.event_name == 'pull_request' || github.ref == 'refs/heads/main'
    needs: verifica
    runs-on: ubuntu-24.04
    timeout-minutes: 45
    steps:
      - uses: actions/checkout@<sha>  # v4
      - run: make test-all security-scan
  pacchetto:
    if: github.ref == 'refs/heads/main'
    needs: integrazione
    runs-on: ubuntu-24.04
    outputs:
      digest: ${{ steps.build.outputs.digest }}
    steps:
      - uses: actions/checkout@<sha>  # v4
      - id: build
        run: make image push-image
        env:
          REGISTRY_TOKEN: ${{ secrets.REGISTRY_TOKEN }}
  staging:
    needs: pacchetto
    runs-on: ubuntu-24.04
    environment: staging
    concurrency: staging
    steps:
      - run: ./scripts/deploy.sh staging "$DIGEST"
        env:
          DIGEST: ${{ needs.pacchetto.outputs.digest }}
  produzione:
    needs: [pacchetto, staging]
    runs-on: ubuntu-24.04
    environment: production
    concurrency: production
    steps:
      - run: ./scripts/deploy.sh production "$DIGEST"
        env:
          DIGEST: ${{ needs.pacchetto.outputs.digest }}
```

`<sha>` è l'hash completo del commit dell'azione: un tag si può spostare. `make ...` e `deploy.sh` sono i comandi del progetto.

La voce per `project.yaml`, da far confermare all'utente:

```yaml
checks:
  pipelines:
    .github/workflows/ci.yml:
      production: [produzione]
      other: [verifica, integrazione, pacchetto, staging]
```

## Approvazione

- Il file non può contenere l'approvazione: `environment: production` è solo un nome. Se l'ambiente non esiste GitHub lo crea **senza protezioni** e il lavoro parte da solo. I revisori obbligatori si impostano in *Settings > Environments*, e la loro disponibilità per i repository privati dipende dal piano.
- Per questo `secret-refs.py` dà `APPROVAL_NOT_VERIFIABLE` anche sul modello qui sopra. La prova è una lettura di `repos/<proprietario>/<repo>/environments/production` nell'API di GitHub, che deve mostrare `required_reviewers` in `protection_rules`: chiedila "tramite il manager" e citala nel report.
- `workflow_dispatch` non è un'approvazione: avvia chiunque abbia accesso in scrittura.
- `environment` sta sul lavoro che rilascia, non su uno prima: `needs` con `if: always()` lo salterebbe.
- Un'azione composita (`action.yml`) si classifica come un lavoro di nome `runs`. Un `environment` lì non esiste: l'approvazione è del flusso che la chiama.

## Errori tipici

- `${{ github.event.pull_request.title }}` dentro `run:` esegue testo altrui: passalo in `env:` e usa `"$TITOLO"`.
- `pull_request_target` con il checkout del codice della PR dà i segreti a chi apre la PR.
- `secrets: inherit` passa tutto al flusso chiamato: elenca solo i nomi che servono.
- Per il cloud usa l'identità federata (`permissions: id-token: write` nel solo lavoro che la usa), non chiavi a lunga durata.
- Cache: `actions/setup-node` e simili hanno `cache:`. Con `actions/cache` la chiave contiene `hashFiles('**/package-lock.json')`.
- Matrice: `fail-fast: false` se vuoi vedere tutti i risultati; un solo lavoro a valle con `needs` come controllo obbligatorio del ramo.
