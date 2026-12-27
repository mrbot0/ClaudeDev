# Cargo

File: `Cargo.toml` e `Cargo.lock`. In un workspace il lockfile è uno solo, nella cartella principale. Il lockfile si committa, soprattutto per i programmi.

## Regola di sicurezza

`cargo build`, `cargo check` e `cargo test` compilano ed eseguono i `build.rs` e le macro procedurali delle dipendenze. `cargo metadata`, `cargo update`, `cargo add` e `cargo tree` non compilano: per i controlli usa questi.

## Comandi

| Scopo | Comando |
|---|---|
| Verificare il lockfile | `cargo metadata --locked --format-version 1` |
| Rigenerarlo con il minimo di cambiamenti | `cargo update --workspace` |
| Aggiornare un pacchetto a una versione | `cargo update -p nome@vecchia --precise nuova` |
| Aggiungere un pacchetto | `cargo add nome@versione` (`--dev`, `--build`) |
| Pacchetti in più versioni | `cargo tree --duplicates` |
| Chi porta un pacchetto | `cargo tree --invert nome` |

## Da sapere

- `serde = "1.2"` vuol dire `^1.2`: da 1.2 fino a 2.0 esclusa. Solo `=1.2.3` è esatta.
- Prima della 1.0 cambia l'API la seconda cifra: 0.2 e 0.3 non sono compatibili.
- Due versioni incompatibili possono convivere: è un avviso, non un errore, ma i loro tipi non sono intercambiabili.
- `deps-update.py apply` aggiorna il lockfile dentro l'intervallo di `Cargo.toml`. Fuori dall'intervallo dà `UPDATE_UNSUPPORTED`: cambia il manifest a mano per conservare `features`, `target` e `workspace = true`.
- Le dipendenze inutilizzate non si controllano (`IMPORTS_NOT_CHECKED`): cerca `nome::` nel codice, con `_` al posto di `-`.
