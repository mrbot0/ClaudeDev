# NuGet

Gli script danno `ECOSYSTEM_UNSUPPORTED`: i controlli si fanno con i comandi qui sotto e si dichiarano nel report.

## File

- Dipendenze: `PackageReference` nei file `.csproj`; con la gestione centrale le versioni stanno in `Directory.Packages.props`.
- Lockfile: `packages.lock.json`, solo se il progetto ha `<RestorePackagesWithLockFile>true</RestorePackagesWithLockFile>`.

## Regola di sicurezza

Un pacchetto NuGet può portare file `.props` e `.targets` che MSBuild esegue durante la build. `dotnet restore` valuta i file di progetto: lancialo solo in un progetto di cui l'utente si fida.

## Comandi

| Scopo | Comando |
|---|---|
| Installare dal lockfile | `dotnet restore --locked-mode` |
| Rigenerare il lockfile | `dotnet restore --force-evaluate` |
| Aggiungere o cambiare versione | `dotnet add package Nome --version 1.2.3` |
| Aggiornamenti disponibili | `dotnet list package --outdated` |
| Vulnerabilità, anche indirette | `dotnet list package --vulnerable --include-transitive` |
| Pacchetti abbandonati | `dotnet list package --deprecated` |

## Da sapere

- `Version="1.2.3"` vuol dire "1.2.3 o successiva", non "solo 1.2.3": quella è `[1.2.3]`. Niente versioni con `*` senza lockfile.
- NuGet sceglie la versione più bassa che va bene a tutti.
- Con più sorgenti configura `packageSourceMapping` in `nuget.config`: ogni pacchetto arriva solo dalla sorgente prevista.
- `advisories.py --manifest packages.lock.json` funziona se il lockfile c'è.
