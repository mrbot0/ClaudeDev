# pip, uv e poetry

## Regola di sicurezza

Installare o risolvere un pacchetto distribuito solo come sorgente esegue il suo sistema di build (`setup.py` compreso). Usa solo pacchetti già compilati (wheel). Un pacchetto senza wheel si segnala: non si compila.

## uv

File: `pyproject.toml` e `uv.lock`.

| Scopo | Comando |
|---|---|
| Rigenerare il lockfile | `uv lock --no-build` |
| Verificarlo | `uv lock --check --no-build` |
| Aggiungere un pacchetto | `uv add --no-sync --no-build nome` (`--dev`, `--group G`, `--optional E`) |
| Aggiornarne uno | `uv lock --no-build --upgrade-package nome==versione` |
| Installare dal lockfile | `uv sync --frozen --no-build --no-install-workspace` |
| Chi porta un pacchetto | `uv tree --frozen --invert --package nome` |

`--no-build` vale per i pacchetti di terzi. Il progetto stesso e le cartelle locali vengono comunque preparati con il loro sistema di build: se `pyproject.toml` ha `project.dynamic`, gli script danno `UNSAFE_COMMAND` e non lanciano uv.

## pip e file requirements

File: `requirements.txt` e simili. Sono riproducibili solo con `==` per ogni pacchetto, anche indiretto, e meglio con le impronte.

| Scopo | Comando |
|---|---|
| Installare | `python -m pip install --only-binary :all: --require-hashes -r requirements.txt` |
| Controllare l'ambiente installato | `python -m pip check` |

Se il progetto usa `pip-compile` o `uv pip compile`, modifica il file di partenza (`requirements.in`) e rigenera quello con le versioni. `deps-update.py` non aggiorna questi file.

## poetry

File: `pyproject.toml` e `poetry.lock`.

| Scopo | Comando |
|---|---|
| Verificare | `poetry check --lock` |
| Rigenerare | `poetry lock` |
| Installare | `poetry sync` o `poetry install`, secondo la versione |

`poetry lock` può preparare un sorgente per leggerne i metadati, e non c'è un'opzione che lo escluda: eseguilo in un contenitore. Per questo `deps-update.py` dà `UPDATE_UNSUPPORTED`.

## Da sapere

- Il nome importato può essere diverso da quello del pacchetto: `yaml` è `pyyaml`, `PIL` è `pillow`. `deps-check.py` conosce i casi comuni.
- I nomi dei pacchetti non distinguono maiuscole, `-`, `_` e `.`.
- Un pacchetto con lo stesso nome su un indice privato e su quello pubblico è un rischio: fissa l'indice nella configurazione del gestore.
