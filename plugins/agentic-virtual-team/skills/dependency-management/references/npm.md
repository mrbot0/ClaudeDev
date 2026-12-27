# npm

File: `package.json` e `package-lock.json` (o `npm-shrinkwrap.json`). Il lockfile sta accanto al `package.json` principale; con i workspace è uno solo.

## Regola di sicurezza

`preinstall`, `install`, `postinstall` e `prepare` eseguono codice dei pacchetti. Ogni comando che installa porta `--ignore-scripts`. Un pacchetto che ne ha davvero bisogno si dichiara nel report e lo decide l'utente.

## Comandi

| Scopo | Comando |
|---|---|
| Rigenerare il lockfile dal manifest | `npm install --package-lock-only --ignore-scripts` |
| Aggiungere un pacchetto | `npm install --package-lock-only --ignore-scripts nome@versione` (`--save-dev` per lo sviluppo) |
| Togliere un pacchetto | `npm uninstall --package-lock-only --ignore-scripts nome` |
| Installare dal lockfile | `npm ci --ignore-scripts` |
| Chi porta un pacchetto | `npm ls nome --all` |
| Licenza e versioni | `npm view nome license versions` |

## Da sapere

- `npm install nome@versione` riscrive la specifica con `^`. Con `--save-exact` resta esatta, con `--save-prefix=~` resta `~`. `deps-update.py` conserva la forma che trova.
- `npm outdated` senza `node_modules` può tralasciare dei pacchetti: per questo le proposte usano `npm view`.
- `npm ci` cancella `node_modules` e lo ricrea.
- `ERESOLVE` è un conflitto tra `peerDependencies`: cerca versioni compatibili. `--force` e `--legacy-peer-deps` lo nascondono.
- Una dipendenza indiretta vulnerabile che il pacchetto padre non aggiorna si forza con `overrides` in `package.json`, con il motivo nel report.
- pnpm, yarn e bun non sono gestiti dagli script: usa `pnpm install --lockfile-only --ignore-scripts` e l'equivalente del gestore in uso, poi dichiara i controlli fatti a mano.
