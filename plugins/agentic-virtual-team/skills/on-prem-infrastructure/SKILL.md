---
name: on-prem-infrastructure
description: Own-server infrastructure method for Agentic Virtual Team - server configuration as code with Ansible or PowerShell DSC, check mode only after a recorded approval, services, TLS certificates, open ports compared with an existing survey, backup and restore drill, and server releases in an agreed window.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# on-prem-infrastructure

## Quando usare questa skill

Quando il prodotto gira su server dell'utente o dell'azienda che il progetto deve configurare: macchine virtuali in casa, Windows Server e IIS, un server in affitto gestito a mano. La precarica `OnPremInfrastructure`, che in quel caso prende il posto di `InfrastructureProvisioning`. Risorse create in un cloud, o con Terraform: `infrastructure-as-code`.

Le fonti citate sono state lette il 2026-12-27.

## 1. Regole

- **Nessuno script applica.** `config-check.py` legge i file (`lint`) o chiede ai server che cosa cambierebbe (`check`).
- **Ogni prova vuole il sì dell'utente**, in ogni ambiente. In prova Ansible e DSC si collegano ai server e possono eseguire codice del progetto, su questa macchina e sui server: quale, leggendo i file non si può dire.
- **Produzione**: nessuna modifica senza approvazione e senza una finestra concordata, con inizio, fine e fuso orario.
- Niente a mano sul server. Una correzione urgente fatta a mano torna subito nel codice, altrimenti la prossima applicazione la cancella.
- Credenziali e chiavi le configura l'utente. Non chiederle, non leggerle, non copiarle nel report.

## 2. Configurazione come codice

| Server | Strumento | Nota |
|---|---|---|
| Linux, o misti | Ansible | si lancia da Linux, macOS o WSL, mai da Windows |
| solo Windows, con DSC già in uso | PowerShell DSC 1.1 | vuole Windows PowerShell 5.1; lo script non conosce DSC v3 |
| pochi server mai automatizzati | Ansible, un ruolo alla volta | prima si descrive ciò che c'è, poi si cambia |

Se il progetto ne ha già uno, si tiene. Dichiara in `project.yaml` che cosa si prova, per ambiente:

```yaml
onprem:
  ansible:
    staging: {folder: infra/ansible, playbook: site.yml, inventory: inventari/staging.ini}
    production: {folder: infra/ansible, playbook: site.yml, inventory: inventari/produzione.ini}
  dsc:
    staging: {folder: infra/dsc/staging}
```

- `playbook` e `inventory` sono percorsi dentro `folder`; per DSC `folder` contiene i file `.mof`, uno per server. Opzioni aggiuntive non si possono dichiarare.
- Un inventario per ambiente, mai un gruppo `produzione` nello stesso file.
- Ruoli e collezioni in un `requirements.yml` con la versione esatta.
- **Idempotenza**: la seconda applicazione non cambia niente. `command` e `shell` solo se manca un modulo, con `creates` o `removes`: senza, in prova Ansible li salta e il loro effetto non si vede.
- `check_mode: false` esegue il compito davvero anche in prova (docs.ansible.com, "Validating tasks"). Va bene solo per una lettura che serve ai compiti dopo.
- **Segreti**: Ansible Vault o un deposito di segreti. In un MOF le password sono in chiaro se non si cifra con un certificato (learn.microsoft.com, "Securing the MOF File"). `no_log: true` sui compiti che ne maneggiano uno.
- `host_key_checking` resta acceso: spento, chiunque può fingersi il server.

## 3. Lint e prova

Prima il lint, che non si collega a niente:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/on-prem-infrastructure/scripts/config-check.py" --root "${CLAUDE_PROJECT_DIR}" lint --tool ansible --env staging
```

`ansible-lint` può caricare regole e plugin dalla cartella del progetto, come `eslint` fa con la sua configurazione: vale la stessa fiducia che si dà al codice del progetto. Su un progetto di origine sconosciuta non lanciarlo.

Poi la prova, in quattro passi:

1. Lancia `check` senza approvazione. Non parte niente: esce `PLAN_NEEDS_APPROVAL` con i server a cui si collegherebbe, se possono essere di produzione, il programma che partirebbe e la riga da approvare.

```
python "${CLAUDE_PLUGIN_ROOT}/skills/on-prem-infrastructure/scripts/config-check.py" --root "${CLAUDE_PROJECT_DIR}" check --tool ansible --env staging
```

2. Passa al manager il messaggio **intero** e la riga copiata identica, per un'`action` (`user-checkpoint`), e chiudi con `NEEDS_CONTEXT`. La riga vale solo da sola su una riga di `question`, scritto con `|`: nel testo sotto, o in fondo a una frase, `approval.py create` la rifiuta.

```yaml
question: |
  Autorizzi la prova della configurazione sui server di staging?
  config check: staging ansible infra/ansible/site.yml infra/ansible/inventari/staging.ini sha256:<impronta>
options:
  - id: approve
    label: "Autorizzo"
    consequences: "La prova si collega ai server elencati sotto e può eseguire codice del progetto; non applica niente"
  - id: reject
    label: "Non autorizzo"
    consequences: "La configurazione resta non provata e non si può applicare"
```

3. Richiamato con l'`APR`, ripeti il comando con `--approval`:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/on-prem-infrastructure/scripts/config-check.py" --root "${CLAUDE_PROJECT_DIR}" check --tool ansible --env staging --approval APR-0001
```

4. Leggi `hosts`: per ogni server quanti compiti cambierebbero qualcosa. Un numero che non ti aspetti è una domanda, non un dettaglio.

- Se con `--approval` esce ancora `PLAN_NEEDS_APPROVAL`, il messaggio comincia con il motivo: la riga non era in `question`, o dopo il sì sono cambiati la cartella o il programma. Non richiedere la stessa cosa senza averlo corretto.
- In una cartella scrivibile da tutti, come `/mnt/c` in WSL, Ansible ignora l'`ansible.cfg` del progetto e lo dice solo in un avviso: `ansible --version`, riga `config file`, dice quale legge. Tieni il progetto nel disco di Linux.
- La riga contiene l'impronta della cartella (senza `.git`) e del programma che parte. **Se cambia un file, o `tools.ansible-playbook`, serve un sì nuovo**: finisci le modifiche e il lint, poi chiedi.
- Il messaggio dice ciò che l'impronta non copre: ruoli e collezioni installati altrove, i percorsi dell'`ansible.cfg` (`roles_path`, `library`), i file citati con `../` o un percorso assoluto. Dillo a chi approva. Un'inclusione o un ruolo che porta fuori dalla cartella è `LINT_ERROR`: la prova non parte, porta il file dentro. Con una variabile nel percorso non si può dire: resta l'avviso.
- I rilievi che accompagnano la domanda (`CHECK_MODE_BYPASS`, segreti, chiavi degli host) aiutano a decidere e **non sono completi**: lookup, plugin e il `TestScript` delle risorse `Script` non si riconoscono.
- `servers_complete: false`: l'elenco dei server può mancare di qualcuno, anche di produzione. Succede con un inventario dinamico, cifrato, con intervalli o di forma non riconosciuta, con un file cifrato o saltato (`FILE_SKIPPED` dice quale: con Ansible Vault è la norma), con collezioni installate nella cartella e con `delegate_to`, `add_host` o `local_action`. Elenca tu i server, o fallo dire a chi li gestisce. In una cartella di inventario tieni solo elenchi con un `[gruppo]`: chiavi e note vanno altrove.
- Le uscite degli strumenti contengono segreti e non vengono riportate. Per capire un errore l'utente rilancia il comando a mano. `--diff` mostra anche i segreti: mai in un file o in un report.
- `TASKS_NOT_CHECKED`: compiti saltati, compiti recuperati da un `rescue`, server dell'inventario senza esito. `pass` non vale per quelli.

## 4. Applicare

Un'applicazione è una seconda decisione, con una sua `action`, anche in staging. Il sì vale **una volta sola** e solo dentro la finestra.

1. Prova riuscita e capita. Chiedi il sì **a ridosso della finestra**: uno già salvato in Git decade (`APPROVAL_COMMITTED`). Vale anche per il sì della prova, che al passo 2 serve ancora: se nel frattempo la memoria è finita in un commit, chiedili insieme, nuovi tutti e due. La domanda contiene, da sola su una riga, la riga della prova con `config apply:` al posto di `config check:` e in fondo ` window:<inizio>/<fine>`, due orari ISO 8601 con il fuso. Scrivi anche: server, che cosa cambia, come si torna indietro, chi è avvisato.
2. Alla finestra ripeti la prova con la sua approvazione: se la cartella o il programma sono cambiati viene rifiutata, e si ricomincia. Con `pass` l'uscita ha `apply_command`, il comando da lanciare.
3. Guarda l'ora (`date -Iseconds`): deve stare nella finestra, con il tempo per finire e per tornare indietro. Se no, fermati.
4. Subito prima di applicare controlla il sì. Fuori dalla finestra dà `OUTSIDE_WINDOW` e il sì resta com'è: se è passata ne serve uno nuovo. `--once` lo segna come usato: un secondo tentativo dà `APPROVAL_STALE` e vuole un sì nuovo, anche se l'applicazione è fallita.

```
python "${CLAUDE_PLUGIN_ROOT}/skills/user-checkpoint/scripts/approval.py" --root "${CLAUDE_PROJECT_DIR}" check --id APR-0002 --line "config apply: staging ansible infra/ansible/site.yml infra/ansible/inventari/staging.ini sha256:<impronta> window:2027-01-12T22:00+01:00/2027-01-12T23:00+01:00" --once
```

5. Solo con `pass` lancia `apply_command` così com'è, in una shell senza `ANSIBLE_*`: una variabile rimasta cambierebbe ciò che si è provato. In bash: `( unset $(compgen -e ANSIBLE_); <apply_command> )`. Per DSC `apply_command` è per PowerShell. Non riscriverlo e non aggiungere opzioni: ha lo stesso programma, gli stessi argomenti e le stesse variabili della prova. Un valore `***` è stato tolto perché può essere un segreto: il comando lo completa e lo lancia l'utente.
6. Più server che fanno lo stesso lavoro: uno alla volta (`serial: 1`, `max_fail_percentage: 0` nel playbook, prima della prova), con un controllo di salute prima del successivo.
7. Ripeti la prova: deve dire zero modifiche. Se no, un compito non è idempotente.

Se qualcosa fallisce a metà si torna indietro con il piano, non si ripara a mano.

## 5. Servizi

- Un utente dedicato senza accesso interattivo; su Windows un account di servizio gestito (gMSA) o l'identità del pool di IIS. Mai `root`, `SYSTEM` o un amministratore di dominio.
- Avvio automatico, riavvio dopo un errore con attesa crescente, limite di memoria. Provalo: riavvia il server di staging e guarda che cosa torna su da solo.
- Log con rotazione e spazio massimo; orologio sincronizzato; aggiornamenti di sistema con un giorno fisso e un responsabile.
- Firewall chiuso, con aperte solo le porte dichiarate. Amministrazione (SSH, RDP, WinRM) solo dalla rete di gestione.

## 6. Certificati

```
python "${CLAUDE_PLUGIN_ROOT}/skills/on-prem-infrastructure/scripts/cert-check.py" --root "${CLAUDE_PROJECT_DIR}" --file infra/tls/fullchain.pem --name app.example.com
python "${CLAUDE_PLUGIN_ROOT}/skills/on-prem-infrastructure/scripts/cert-check.py" --root "${CLAUDE_PROJECT_DIR}" --env staging
```

- `--file`: controlla validità, nomi e catena, **non le firme** (`signatures_verified: false`). `--env` si collega a un ambiente di prova ammesso in `dast_allowlist` e le verifica. Il certificato della produzione si controlla solo da file.
- `CERT_USAGE_INVALID`: con l'uso esteso presente deve esserci `serverAuth`. Il solo `anyExtendedKeyUsage` non basta: OpenSSL lo rifiuta. `CERT_ALGORITHM`: RSA sotto 2048 bit, firma SHA-1 o MD5; di un tipo non riconosciuto è un avviso, da guardare a mano. La revoca non si controlla. `checked_at` è l'ora usata per le scadenze: se non è quella vera, l'esito non vale.
- **Ordine nel file**: server, poi intermedi; la radice non serve. Un intermedio mancante spesso non si vede dal browser e rompe le app: è `CERT_CHAIN_INVALID`.
- Autorità interna all'azienda: `--ca infra/tls/ca-azienda.pem`. Senza, una catena intera con una radice che questa macchina non conosce è `not_run`, non un errore.
- **Nomi**: conta solo l'elenco SAN, non il CN. `*.example.com` copre `api.example.com`, non `example.com` né `a.b.example.com` (RFC 9525).
- **Chiave privata**: mai nel progetto. `PRIVATE_KEY_FOUND` vuol dire che è nel file: va spostata, e se il file era in Git va **sostituita**, non solo tolta.
- **Rinnovo automatico, a due terzi della durata.** Le durate scendono: il massimo pubblico è 200 giorni dal 15 marzo 2026, 100 dal 15 marzo 2027, 47 dal 15 marzo 2029 (CA/Browser Forum, SC-081v3); Let's Encrypt passa da 90 a 64 giorni il 10 febbraio 2027 e a 45 il 16 febbraio 2028. Un rinnovo a mano segnato in calendario non regge. Dopo il rinnovo il servizio va ricaricato: è il passo che si dimentica.
- Soglia di `CERT_EXPIRING`: 30 giorni, o un quarto della durata se è meno. Con il rinnovo a due terzi non scatta mai: se scatta, il rinnovo è rotto.

## 7. Porte

`ports-check.py` confronta e **non apre connessioni**. Il rilievo lo fa chi gestisce i server, sui propri server: tu non fai scansioni.

| Formato | Come si ottiene | Che cosa vede |
|---|---|---|
| `nmap` | da un'altra macchina: `nmap -p- -sT -oX porte.xml <server1> <server2>` | ciò che si raggiunge davvero, firewall compreso |
| `ss` | sul server Linux: `ss -tuln > porte.txt` | ciò che è in ascolto; il firewall no |
| `windows` | sul server Windows, con il comando qui sotto | come `ss`, solo TCP |

```
Get-NetTCPConnection -State Listen | Select-Object LocalAddress,LocalPort,State | Export-Csv -NoTypeInformation -Encoding utf8 porte.csv
```

Il file di `ss` si consegna intero: senza l'intestazione è passato da un filtro, ed è `not_run`. **Un rilievo di nmap copre tutti i server dell'elenco**, nello stesso comando: quelli che mancano danno `SCAN_INCOMPLETE`. nmap guarda una versione di IP per volta: per i server con IPv6 servono un secondo rilievo con `-6` e **un secondo elenco**, con gli indirizzi IPv6 in `address`; per l'UDP, `-sU`. Con `ss` e `windows` il rilievo è di un server solo, e l'elenco pure: `infra/porte/web-1.yml`.

```yaml
hosts:
  web-1: {address: 10.0.0.5, open: [22/tcp, 443/tcp]}
  srv-win: {address: 10.0.0.9, open: [443/tcp, 5986/tcp, 49664-49700/tcp]}
```

```
python "${CLAUDE_PLUGIN_ROOT}/skills/on-prem-infrastructure/scripts/ports-check.py" --root "${CLAUDE_PROJECT_DIR}" --expected infra/porte.yml --scan infra/rilievi/porte.xml --format nmap
```

Con `ss` e `windows` serve `--host web-1`. Un intervallo è tollerato, non obbligatorio. Una porta fuori da ciò che il rilievo ha guardato non è chiusa: è sconosciuta (`SCAN_INCOMPLETE`). Per una porta inattesa trova il servizio e chi lo usa **prima** di chiuderla; non aggiungerla all'elenco solo per far passare il controllo.

**Non segnalare** una porta in ascolto solo su `127.0.0.1`.

## 8. Backup e ripristino

- Tre copie, due supporti diversi, una fuori sede e **non scrivibile dal server** che si salva: un ransomware cancella anche i backup che raggiunge.
- Si salvano dati, segreti e chiavi (cifrati, a parte) e ciò che non sta nel codice. La configurazione si rifà dal codice.
- Il ripristino si prova con `restore-drill.py` (`observability-sre`), in staging, su un server vuoto almeno la prima volta. La durata si confronta con il tempo che il requisito ammette. **Senza una prova riuscita il lavoro non è finito.**

## 9. Rilascio su server propri

1. Finestra concordata con chi usa il servizio e con chi gestisce i server: inizio, fine, fuso, contatto, momento oltre il quale si torna indietro.
2. Server pronti in staging con la stessa configurazione della produzione; differenze scritte.
3. Il rilascio dell'applicazione lo fa `DeploymentOrchestrator` con `release-gate` e `deployment-strategy`. Due server dietro un bilanciatore: uno alla volta. Un server solo: cartella per versione e collegamento da spostare, con fermo dichiarato.
4. Dopo: `health-check.py` (`deployment-strategy`), certificati, porte, avvio automatico.

## Script

| Comando | Cosa fa | Codici |
|---|---|---|
| `config-check.py lint --tool ansible\|dsc --env E` | segreti in chiaro, chiavi degli host, `check_mode`, poi `ansible-lint` o PSScriptAnalyzer (con le regole predefinite: il `PSScriptAnalyzerSettings.psd1` del progetto non si legge, perché può caricare codice); non si collega | `PLAINTEXT_SECRET`, `LINT_ERROR` (`fail`, anche per un'inclusione fuori dalla cartella); `CHECK_MODE_BYPASS` (avviso); `TOOL_NOT_INSTALLED`, `NO_CHECKS_CONFIGURED`, `NO_FILES`, `FILE_SKIPPED` se un file è troppo grande (`not_run`) |
| `config-check.py check --tool T --env E [--approval APR]` | che cosa cambierebbe sui server, senza cambiarlo; con `pass`, `apply_command` | `PLAN_NEEDS_APPROVAL`, `CHECK_MODE_FAILED` (anche se la cartella è cambiata durante la prova), `LINT_ERROR`, `INPUT_INVALID` per nomi non stampabili (`fail`); `CHECK_MODE_BYPASS`, `TASKS_NOT_CHECKED`, `FILE_SKIPPED` (avvisi); `NOT_ENOUGH_DATA`, `TOOL_NOT_INSTALLED` (`not_run`); `TOOL_ERROR`, `TOOL_TIMEOUT` (`error`) |
| `cert-check.py --file F --name N \| --env E [--ca F] [--days N]` | scadenza, nomi, catena, uso | `CERT_USAGE_INVALID`, `CERT_EXPIRED`, `CERT_EXPIRING`, `CERT_NOT_YET_VALID`, `CERT_NAME_MISMATCH`, `CERT_CHAIN_INVALID`, `PRIVATE_KEY_FOUND`, `TARGET_NOT_ALLOWED` (`fail`); `CERT_ALGORITHM` (`fail`, o avviso se il tipo non è riconosciuto); `ENV_NOT_READY` (`not_run`) |
| `ports-check.py --expected F --scan F --format nmap\|ss\|windows [--host H]` | porte attese contro un rilievo già fatto | `UNEXPECTED_OPEN_PORT`, `EXPECTED_PORT_CLOSED` (`fail`); `SCAN_INCOMPLETE` (`not_run`, o avviso per UDP e IPv6) |

`not_run` non è un successo: scrivi nel report che cosa non è stato controllato, su quale server e perché.
