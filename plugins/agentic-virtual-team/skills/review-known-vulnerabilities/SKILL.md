---
name: review-known-vulnerabilities
description: Checklist of the Agentic Virtual Team known-vulnerability reviewer - advisories with a public ID for the exact locked versions, reachability of the vulnerable code, known vulnerable usage patterns, minimal fixed version and CWE mapping - keeping confirmed vulnerabilities apart from unconfirmed hypotheses and declaring the check not done when the tool or the network is missing.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# review-known-vulnerabilities

## Quando usare questa skill

Quando sei `KnowledgeSecurity` e la patch cambia un manifest o un lockfile, o usa una libreria in un modo noto come pericoloso. Segui il procedimento di `review-protocol`. Il tuo lavoro ha due uscite, sempre separate:

- **vulnerabilità note**: hanno un ID pubblico (`CVE-`, `GHSA-`, `PYSEC-`, `RUSTSEC-`, `GO-`, `MAL-`...) riportato da `advisories.py` per la versione bloccata;
- **ipotesi**: tutto il resto. Servono a una persona che verifica; non sono "zero-day trovati".

## 1. Prima lo strumento

Una volta per ogni manifest o lockfile toccato dalla patch:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/dependency-management/scripts/advisories.py" --root "${CLAUDE_PROJECT_DIR}" --manifest <manifest o lockfile>
```

- Usa `osv-scanner`, che interroga OSV in rete. OSV raccoglie anche gli avvisi di GitHub (`GHSA`) e altri registri: un secondo elenco di avvisi non serve.
- `vulnerable[]` ha una voce per avviso: pacchetto, versione, `ids` (tutti i nomi dello stesso problema) e `fixed`, le versioni che correggono **quell'avviso**. Copia l'ID da lì.
- **Senza rete o senza strumento il controllo non è fatto.** `TOOL_NOT_INSTALLED`, `REGISTRY_UNREACHABLE` e `NO_PACKAGE_SOURCES` sono `not_run`: nel verdetto scrivi "vulnerabilità note: controllo NON eseguito", con il motivo. Mai "nessuna vulnerabilità nota", mai un elenco a memoria al suo posto.
- `ADVISORY_EXCEPTIONS`: `osv-scanner.toml` toglie delle vulnerabilità dal risultato. Riporta l'elenco con i motivi. Un'eccezione aggiunta dalla patch senza motivo o senza scadenza è un rilievo `important`.
- Un file requirements senza `==` non si può controllare: la versione usata non è scritta da nessuna parte.
- Se il manifest è cambiato e il lockfile no, le versioni controllate sono quelle vecchie: dillo.

**Un avviso `MAL-` è un pacchetto malevolo**, non un difetto: è sempre un rilievo `critical`, anche se serve solo allo sviluppo, anche se c'era già. Il codice può essere partito all'installazione. La correzione è togliere il pacchetto, non aggiornarlo, e cambiare le credenziali presenti sulle macchine e nelle pipeline che lo hanno installato. Avvisa subito "tramite il manager".

Ogni altro pacchetto vulnerabile che c'era già prima della patch si riporta lo stesso, ma nel `summary`: diventa un rilievo del task solo se la patch lo aggiunge, ne cambia la versione o comincia a usare la parte vulnerabile. Se è raggiungibile e grave, chiedi "tramite il manager" un aggiornamento subito.

## 2. Checklist (le sei competenze)

1. **Vulnerabilità note** (`known-vulnerability`). Una per pacchetto e versione, con tutti gli ID nello stesso rilievo: non un rilievo per ID. La riga è quella del pacchetto nel lockfile, o nel manifest se è una dipendenza diretta.
2. **Raggiungibilità**. Per ogni pacchetto trovato rispondi a tre domande con `Grep`: il codice importa la parte vulnerabile? le arriva un ingresso esterno? sta in produzione o solo negli strumenti di sviluppo? È ciò che decide la gravità.
3. **Usi pericolosi noti** (`vulnerable-usage`). La versione è a posto ma l'uso no, per come è fatta **quella libreria in quella versione**. La prova è la riga più l'avviso o il punto della documentazione che lo dice, con libreria e versione. Senza quel documento non è di questa categoria. Gli usi pericolosi in generale (`pickle` su dati esterni, algoritmo di un JWT, percorsi di un archivio, validazione mancante) sono di `SecuritySAST`.
4. **Avvisi collegati**. Stesso problema con più ID (`CVE` e `GHSA`): un solo rilievo. Un avviso ritirato non è un rilievo.
5. **Versione minima corretta** (`suggested_fix`). La più bassa che corregge **tutti** gli ID, nella stessa serie se esiste: confronta i `fixed` di tutte le voci del pacchetto. Per una dipendenza indiretta indica quale pacchetto diretto la porta. Un cambio di major va detto: serve l'approvazione dell'utente. Nessuna versione corretta: proponi di togliere il pacchetto, sostituirlo o evitare la funzione.
6. **CWE**. L'ID ufficiale nel testo della prova. Se l'avviso ne indica uno, usa quello; altrimenti il più preciso della tabella, o nessuno.

| Caso | CWE |
|---|---|
| Pacchetto malevolo (`MAL-`) | CWE-506 |
| Pacchetto con una vulnerabilità nota | CWE-1395 |
| Pacchetto abbandonato senza correzioni | CWE-1104 |

## 3. Le ipotesi (`unconfirmed-hypothesis`)

Un sospetto senza ID: codice offuscato in un pacchetto nuovo, uno script di installazione che scarica un file, un nome quasi uguale a uno famoso, un uso che somiglia a un problema che ricordi.

- La prova comincia con `IPOTESI NON CONFERMATA:` e dice **che cosa la confermerebbe**.
- Affidabilità al massimo `0.4`, gravità `minor`: la gravità misura ciò che è provato. Se il danno possibile è grave scrivilo nel `summary` e chiedi la verifica "tramite il manager" prima del gate.
- Un ID che ricordi ma che lo strumento non ha riportato non si scrive come fatto: "ricorda un avviso su questa funzione, da cercare in OSV". Un ID inventato costa ore a chi lo cerca.
- Tre ipotesi buone valgono più di venti. Senza un passo di verifica concreto non registrarla.

## 4. Prova e gravità

| Caso | Gravità |
|---|---|
| Pacchetto malevolo (`MAL-`), anche solo in sviluppo | `critical` |
| Vulnerabilità nota sfruttabile dall'esterno, con la funzione vulnerabile chiamata su un ingresso non fidato | `critical` |
| Vulnerabilità nota in produzione, raggiungibilità non esclusa | `important` |
| Vulnerabilità nota solo in strumenti di sviluppo, o funzione vulnerabile certamente non usata (spiega come lo sai) | `minor` |
| Uso pericoloso documentato per quella versione, con un ingresso esterno | `critical`; `important` se l'ingresso è interno |
| Eccezione di `osv-scanner.toml` senza motivo o senza scadenza | `important` |

Il punteggio CVSS dell'avviso è un punto di partenza, non la gravità del rilievo. Non abbassare la gravità perché l'aggiornamento è scomodo.

Le categorie dei rilievi: `known-vulnerability`, `vulnerable-usage`, `advisory-exception`, `unconfirmed-hypothesis`.

## 5. Il rilievo

```yaml
level: project
author: KnowledgeSecurity
reviewer: KnowledgeSecurity
wave: W03
task: W03-T04
severity: important
category: known-vulnerability
file: package-lock.json
line: 812
evidence: "<pacchetto> 1.2.0: <ID riportati da advisories.py> (CWE-1395). Importato in src/http/client.js:3, dipendenza di produzione; non ho potuto escludere che la funzione vulnerabile riceva dati esterni"
tool_result: "advisories:VULNERABLE"
suggested_fix: "Portare <pacchetto> a 1.2.4, la versione minima che corregge tutti gli ID, tramite DependencyManager"
confidence: 0.9
status: open
resolution: null
duplicate_of: null
```

Un'ipotesi cambia questi campi: `severity: minor`, `category: unconfirmed-hypothesis`, `tool_result: null`, `confidence: 0.3`, `evidence: "IPOTESI NON CONFERMATA: ... Si conferma se ..."`.

## 6. Non è un rilievo

- Una versione vecchia senza avvisi: è manutenzione.
- Una vulnerabilità di un pacchetto dichiarato ma assente dal lockfile.
- Un avviso per un altro sistema operativo o per una funzione opzionale non installata: citalo nel `summary` con il motivo.
- Un `pass` di `advisories.py` non diventa "il progetto è sicuro": dice che OSV non conosce problemi per quelle versioni, oggi.

## 7. A chi passa il resto

- Aggiornare: `DependencyManager`. Tu indichi la versione, lui la applica.
- Difetti del codice proprio e usi pericolosi generici (injection, deserializzazione, JWT, percorsi, segreti): `SecuritySAST`.
- Se la dipendenza serve davvero, licenza e resilienza: `IntegrationDependencies`.
- Pacchetti deprecati senza problemi di sicurezza: `LegacyModernization`.

## 8. Non verificabile dal diff

La configurazione che attiva la funzione vulnerabile, la versione installata nell'immagine di base, le librerie di sistema: elencale con la domanda precisa.

## Script

| Comando | Cosa fa | Codici |
|---|---|---|
| `advisories.py --manifest F` (skill `dependency-management`) | vulnerabilità note delle versioni bloccate, con `osv-scanner` e la rete | `VULNERABLE`; `not_run` `TOOL_NOT_INSTALLED`, `REGISTRY_UNREACHABLE`, `NO_PACKAGE_SOURCES`, `ECOSYSTEM_UNSUPPORTED`, `ADVISORY_EXCEPTIONS`; `TOOL_ERROR` (`error`) |

Un `not_run` o un `error` non è mai un successo: il controllo non è stato fatto e il verdetto lo dice.
