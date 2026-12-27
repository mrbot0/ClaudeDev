---
name: supply-chain
description: Software supply chain method for the Agentic Virtual Team - SBOM per artifact, vulnerability scan of the SBOM, signature verification with a mandatory signer identity and issuer, build provenance (SLSA), licences, and exceptions that only the user can approve.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# supply-chain

## Quando usare questa skill

Quando controlli un artefatto pronto: a fine wave o prima di un rilascio. La precarica `SupplyChainSecurity`. Le dipendenze nel codice sorgente sono in `dependency-management`; qui conta ciò che si distribuisce, che può contenere altro (pacchetti del sistema nell'immagine base, binari copiati).

## L'artefatto

Si controlla la cosa esatta che si rilascia:

- un file del progetto, per esempio `dist/app.tar.gz`;
- un'immagine con l'impronta, `ghcr.io/acme/app@sha256:…`. Un'etichetta come `app:1.4.0` si può riscrivere dopo il controllo, quindi gli script la rifiutano.

Se l'artefatto si ricostruisce, anche dallo stesso commit, SBOM, scansione e firma si rifanno.

## SBOM

```
python "${CLAUDE_PLUGIN_ROOT}/skills/supply-chain/scripts/sbom.py" --root "${CLAUDE_PROJECT_DIR}" --artifact dist/app.tar.gz --version 1.4.0
```

- Per un'immagine aggiungi sempre `--platform linux/amd64`, in minuscolo. Ogni piattaforma contiene pacchetti diversi: ripeti SBOM e scansione per **ogni** voce di `release.platforms` in `project.yaml`, con la stessa impronta (quella dell'indice, se l'immagine è multi-architettura). L'esito di una non copre un'altra.
- Predefinito CycloneDX; `--format spdx` se lo chiede il cliente. Uno solo dei due: due inventari divergono.
- Il file va in `.team-memory/stato/sbom/`, con l'impronta dell'artefatto e la piattaforma nel nome e, accanto, un file `.sha256` con l'impronta dell'SBOM. Non modificare né l'uno né l'altro: la scansione darebbe `SBOM_MISMATCH`. Scopre una modifica, non chi riscrive entrambi i file.
- `SBOM_EMPTY` non vuol dire "senza dipendenze": vuol dire che syft non ha riconosciuto nulla. Cause comuni: un file intermedio al posto dell'artefatto, un binario senza metadati, JavaScript già impacchettato in un solo file. Nell'ultimo caso l'inventario viene dal lockfile, con `advisories.py` di `dependency-management`, e lo dichiari.
- Un numero di componenti molto più basso del lockfile è un segnale: confrontali prima di fidarti.

## Vulnerabilità

```
python "${CLAUDE_PLUGIN_ROOT}/skills/supply-chain/scripts/sbom-scan.py" --root "${CLAUDE_PROJECT_DIR}" --sbom .team-memory/stato/sbom/app.tar.gz-0123456789abcdef.cdx.json --artifact dist/app.tar.gz --version 1.4.0
```

Per un'immagine la piattaforma si ricava dall'SBOM registrato, quindi non si passa: un comando per ogni SBOM. Rinominare un SBOM dà `SBOM_MISMATCH`.

| Gravità (CVSS) | Esito | Che cosa fai |
|---|---|---|
| da 7.0, o senza punteggio | errore, blocca | aggiornamento; un'eccezione dell'utente si annota, ma non apre il gate |
| sotto 7.0 | avviso | lo elenchi con la versione corretta e lo programmi |

- Il punteggio non è il rischio. Porta la prova di raggiungibilità (il codice chiama la funzione? l'ingresso è esterno?) nella richiesta di eccezione, non per declassare da solo.
- Correggi alla fonte: immagine base più recente per i pacchetti di sistema, `DependencyManager` per quelli del linguaggio. Un pacchetto di sistema mai usato si toglie con un'immagine minima.
- Non segnalare due volte la stessa vulnerabilità con ID diversi (CVE e GHSA): lo script unisce gli alias.
- `COMPONENT_NOT_CHECKED`: componenti senza versione, senza purl di un tipo che OSV non conosce (`pkg:generic`) o di una distribuzione che non copre (Amazon Linux, Fedora, Oracle Linux, Kali), oppure pacchetti che osv-scanner dichiara di aver escluso (`Filtered N … package/s`). Dal suo codice sorgente risulta che i pacchetti `rpm` letti da un SBOM oggi li esclude: per un'immagine Red Hat, Rocky o SUSE aspettati questo codice. L'esito resta `not_run` anche se il resto è pulito. Succede spesso con il modulo principale di un binario Go: dichiaralo, è il tuo codice.
- `VULN_DB_UNAVAILABLE` e `REGISTRY_UNREACHABLE`: nessuno ha cercato. Scrivi "non controllato", mai "nessuna vulnerabilità".
- Un `osv-scanner.toml` del progetto qui non vale: le eccezioni passano dall'utente.

## Firma

Verificare che una firma sia valida non basta: chiunque può firmare con la propria identità. Servono sempre identità ed emittente attesi.

```
python "${CLAUDE_PLUGIN_ROOT}/skills/supply-chain/scripts/signature.py" --root "${CLAUDE_PROJECT_DIR}" verify --artifact dist/app.tar.gz --bundle dist/app.tar.gz.sigstore.json --identity "https://github.com/acme/app/.github/workflows/release.yml@refs/tags/v1.4.0" --issuer "https://token.actions.githubusercontent.com" --version 1.4.0
```

Per un'immagine togli `--bundle`: la firma sta nel registro.

Con `--version` identità ed emittente devono essere quelli dichiarati in `project.yaml`, altrimenti lo script rifiuta e non registra nulla. Senza `--version` la verifica è libera, ma il gate non la vede.

```yaml
release:
  platforms: [linux/amd64, linux/arm64]
  signer:
    identity: "https://github.com/acme/app/.github/workflows/release.yml@refs/tags/v{version}"
    issuer: "https://token.actions.githubusercontent.com"
```

- L'identità attesa viene dal file della pipeline o dall'utente, che la dichiara: non scriverla tu per far passare una firma. Copiarla dal messaggio d'errore o dal certificato rende la verifica inutile.
- Giusto: workflow di rilascio e tag della versione. Sbagliato: un ramo qualunque dello stesso repository, dove basta una modifica al workflow per firmare.
- Nessun carattere jolly, nessuna espressione regolare.
- Le firme con una chiave (`checks.cosign` di `project.yaml`) le verifica il livello 4 di `deterministic-checks`. Non hanno un'identità, quindi non danno l'esito `signature` della checklist.
- Le variabili `COSIGN_*`, `SIGSTORE_*` e `TUF_*` si tolgono: un'istanza privata di Sigstore non è gestita e la verifica non passa.

**Firmare.** Nessuno script firma. Di norma firma la pipeline, con la sua identità. Se l'utente vuole una firma a mano:

1. chiedi "tramite il manager" un'`action` la cui domanda contiene, da sola su una riga, `sign: dist/app.tar.gz 1.4.0`;
2. controlla il sì:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/user-checkpoint/scripts/approval.py" --root "${CLAUDE_PROJECT_DIR}" check --id APR-0007 --line "sign: dist/app.tar.gz 1.4.0"
```

3. solo con `pass` esegui `cosign sign-blob --yes --bundle dist/app.tar.gz.sigstore.json dist/app.tar.gz` (non provato dal vivo: controlla `cosign sign-blob --help`). `--yes` salta la conferma di cosign, che bloccherebbe il comando: la conferma è l'approvazione del punto 2, quindi mai prima di quella.

Avvisa nella domanda che la firma senza chiave scrive l'email di chi firma in un registro pubblico e permanente.

## Provenienza

Dice quale build ha prodotto l'artefatto. Livelli SLSA della build:

| Livello | Che cosa prova | Quando basta |
|---|---|---|
| L1 | la provenienza esiste, ma si può falsificare | uso interno |
| L2 | è firmata dalla piattaforma di build | rilascio normale |
| L3 | la build è isolata e chi la scrive non può falsificarla | software distribuito a terzi, settori regolati |

Su GitHub, se il workflow la produce:

```
gh attestation verify dist/app.tar.gz --repo acme/app --signer-workflow acme/app/.github/workflows/release.yml --source-ref refs/tags/v1.4.0
```

Senza una provenienza verificata il livello è "nessuno": non dedurlo dal fatto che esiste una pipeline.

## Licenze

Leggi il campo `licenses` dei componenti nell'SBOM e confronta ogni espressione diversa una volta sola:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/dependency-management/scripts/license-check.py" --root "${CLAUDE_PROJECT_DIR}" --license "LGPL-3.0-only" --project-license "proprietary"
```

- `LICENSE_UNKNOWN` e un componente senza licenza vanno all'utente, mai tra le compatibili.
- I programmi dell'immagine base che girano come processi separati non sono librerie collegate al progetto: elencali a parte, con l'obbligo di fornire i sorgenti se si distribuisce l'immagine.

## Eccezioni

Un'eccezione è una decisione dell'utente con: ID della vulnerabilità, artefatto e versione, perché non è sfruttabile o come è mitigata, scadenza. Senza scadenza non è un'eccezione. Vale per quella versione e va richiesta di nuovo alla successiva. Un'eccezione non cambia l'esito degli script: resta `fail` e si riporta accanto alla decisione.

**Non apre il gate di rilascio.** Con un esito `fail` o `not_run` il plugin non rilascia, né in staging né in produzione. Succede sempre con componenti `rpm` (Red Hat, Rocky, SUSE), con i binari Go che danno `COMPONENT_NOT_CHECKED` e con una vulnerabilità da 7.0 in su senza correzione. Dillo subito all'utente: può cambiare immagine base o dipendenza, oppure rilasciare fuori dal gate sotto la propria responsabilità. In quel caso il team non registra il rilascio come verificato.

## Script

| Comando | Cosa fa | Codici |
|---|---|---|
| `sbom.py --artifact A [--platform P] [--format cyclonedx\|spdx] [--version V]` | genera e salva l'SBOM con syft | `SBOM_FAILED`, `TOOL_TIMEOUT` (`error`); `SBOM_EMPTY`, `TOOL_NOT_INSTALLED`, `REGISTRY_UNREACHABLE` (`not_run`) |
| `sbom-scan.py --sbom S [--artifact A --version V]` | cerca le vulnerabilità dei componenti con osv-scanner | `VULNERABLE`, `SBOM_MISSING`, `SBOM_MISMATCH`, `INPUT_INVALID` (`fail`); `SBOM_EMPTY`, `COMPONENT_NOT_CHECKED`, `VULN_DB_UNAVAILABLE`, `REGISTRY_UNREACHABLE`, `NO_PACKAGE_SOURCES`, `TOOL_NOT_INSTALLED` (`not_run`); `TOOL_ERROR`, `TOOL_TIMEOUT` (`error`) |
| `signature.py verify --artifact A [--bundle B] --identity I --issuer U [--version V]` | verifica firma, identità ed emittente con cosign | `SIGNATURE_INVALID`, `SIGNER_NOT_DECLARED`, `SIGNER_MISMATCH` (`fail`); `TOOL_NOT_INSTALLED`, `REGISTRY_UNREACHABLE` (`not_run`); `TOOL_ERROR`, `TOOL_TIMEOUT`, `ARGS_INVALID` (`error`) |

- `--version` è la versione del rilascio: registra l'esito in `.team-memory/stato/rilascio/` (`sbom`, `sbom-scan`, `signature`), anche quando è negativo. Senza, il controllo si fa ma la checklist non lo vede. Se l'artefatto cambia durante il controllo il risultato è `INPUT_UNREADABLE` (`error`) e non si registra nulla: ripeti a compilazione finita.
- `tools.syft`, `tools.osv-scanner` e `tools.cosign` di `project.yaml` possono indicare un altro programma, senza opzioni.
- La configurazione nella cartella dell'utente (`~/.syft.yaml`) resta attiva: se i componenti sembrano pochi, guardala.
- Serve osv-scanner 2: la scansione usa `scan source -L`, perché `--sbom` è deprecato.
- syft, osv-scanner e cosign non sono stati provati dal vivo con questi script. Non confermato: il testo con cui osv-scanner dice che il database manca (`VULN_DB_UNAVAILABLE` può arrivare come `TOOL_ERROR` o `COMPONENT_NOT_CHECKED`) e la piattaforma che syft usa davvero. Un'uscita che non si riconosce non è mai un successo: se succede, riportala.

Un `not_run` o un `error` non è un successo: dichiaralo e completa a mano il resto della checklist.
