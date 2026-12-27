# Maven e Gradle

Gli script danno `ECOSYSTEM_UNSUPPORTED`: i controlli si fanno con i comandi qui sotto e si dichiarano nel report.

## Regola di sicurezza

I file di build sono codice. `build.gradle` è un programma che Gradle esegue anche solo per elencare le dipendenze, e i plugin di Maven girano durante la build. Lancia questi comandi solo in un progetto di cui l'utente si fida, meglio in un contenitore. Usa il wrapper del progetto (`mvnw`, `gradlew`) e controlla che non sia cambiato senza motivo.

## Maven

File: `pom.xml`. Maven non ha un lockfile: la riproducibilità viene da versioni esatte.

| Scopo | Comando |
|---|---|
| Albero delle dipendenze | `mvn dependency:tree` |
| Usate e non dichiarate, dichiarate e non usate | `mvn dependency:analyze` (compila il progetto) |
| Aggiornamenti disponibili | `mvn versions:display-dependency-updates` |

- Niente intervalli (`[1.0,2.0)`) né `LATEST`; niente `SNAPSHOT` in un rilascio.
- Le versioni stanno in `dependencyManagement` o in un BOM, in un solo punto.
- Con più versioni dello stesso pacchetto vince la più vicina alla radice dell'albero, non la più recente. `requireUpperBoundDeps` di `maven-enforcer-plugin` lo segnala.

## Gradle

File: `build.gradle` o `build.gradle.kts`, spesso `gradle/libs.versions.toml`. Il lockfile (`gradle.lockfile`) c'è solo se il progetto attiva il blocco delle versioni.

| Scopo | Comando |
|---|---|
| Albero delle dipendenze | `./gradlew dependencies` |
| Perché c'è una versione | `./gradlew dependencyInsight --dependency nome` |
| Scrivere il lockfile | `./gradlew dependencies --write-locks` |
| Scrivere le impronte | `./gradlew --write-verification-metadata sha256 help` |

- Il blocco si attiva con `dependencyLocking { lockAllConfigurations() }`.
- `gradle/verification-metadata.xml` contiene le impronte: ogni modifica va guardata riga per riga.
- Tra due versioni Gradle sceglie la più recente.

## Vulnerabilità

`osv-scanner` legge `pom.xml` e `gradle.lockfile`: `advisories.py --manifest pom.xml` funziona.
