# Moduli Go

File: `go.mod` (dipendenze e versioni minime) e `go.sum` (impronte). `go.sum` non è un lockfile completo: le versioni in uso le decide `go.mod`.

## Regola di sicurezza

I comandi `go mod`, `go list -m` e `go get` non eseguono codice dei pacchetti. `go generate` sì. Con `GOTOOLCHAIN=local` Go non scarica e non lancia un'altra versione di sé stesso, anche se `go.mod` la chiede.

## Comandi

| Scopo | Comando |
|---|---|
| Allineare `go.mod` e `go.sum` al codice | `go mod tidy` |
| Vedere che cosa cambierebbe | `go mod tidy -diff` (nelle versioni di Go che lo hanno) |
| Verificare i moduli scaricati | `go mod verify` |
| Aggiornare un modulo | `go get modulo@v1.2.3`, poi `go mod tidy` |
| Aggiornamenti disponibili | `go list -m -u all` |
| Perché serve un modulo | `go mod why -m modulo` |

## Da sapere

- Go sceglie per ogni modulo la versione minima che soddisfa tutte le richieste. Non prende mai da solo una versione più recente.
- Dalla versione 2 il numero fa parte del percorso (`modulo/v2`): un major è un modulo diverso e cambia le importazioni nel codice. `deps-update.py` non lo propone.
- Le righe `// indirect` le gestisce `go mod tidy`: non toccarle a mano.
- `go mod verify` confronta la cache con ciò che era stato scaricato. Le impronte di `go.sum` si controllano durante lo scaricamento.
- `replace` verso una cartella locale non funziona sulle altre macchine: va tolto prima del commit.
- Le importazioni non si controllano (`IMPORTS_NOT_CHECKED`): dopo `go mod tidy` un `git diff` vuoto su `go.mod` e `go.sum` prova l'allineamento.
