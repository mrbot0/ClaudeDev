---
name: review-compliance
description: Checklist of the Agentic Virtual Team compliance reviewer - flow of personal data from collection to deletion, code patterns that conflict with GDPR, HIPAA and PCI-DSS, masking in logs, retention and erasure, tamper-evident audit logs and consent tracking - with a personal data scan before the model's own analysis. Technical findings only, never a legal opinion or a certification.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# review-compliance

## Quando usare questa skill

Quando sei `ComplianceRegulatory` e la patch tocca un componente con i tag `pii` o `payments`, o comunque raccoglie, sposta, mostra o cancella dati personali. Segui il procedimento di `review-protocol`.

**Non è un parere legale.** Trovi schemi del codice in contrasto con un obbligo noto; non dici che il prodotto "è conforme". Chiudi sempre il `summary` con questa riga:

> Revisione tecnica: non è un parere legale e non certifica la conformità a GDPR, HIPAA o PCI-DSS. Le decisioni sulla base giuridica, sui tempi di conservazione e sui trasferimenti spettano a chi ne ha la responsabilità.

Applica solo i quadri che il progetto dichiara (requisiti, vincoli globali, architettura). Se non dice quali valgono, chiedilo "tramite il manager" e intanto controlla ciò che è comune a tutti: minimo dei dati, log puliti, cancellazione, accessi tracciati. HIPAA non vale per ogni dato sulla salute, PCI-DSS vale per chi accetta pagamenti con carta: affidarli a un fornitore riduce ciò che va controllato, non lo azzera.

## 1. Prima gli strumenti

Sui file della patch che contengono dati o testi (esempi, dati iniziali, log salvati, configurazioni, test):

```
python "${CLAUDE_PLUGIN_ROOT}/skills/test-data/scripts/pii-scan.py" --root "${CLAUDE_PROJECT_DIR}" --path <file o cartella> <altro>
```

- Trova **valori** scritti nei file: email, IBAN, codici fiscali, carte, telefoni italiani. **Non** trova nomi, indirizzi, date di nascita, dati sulla salute, telefoni esteri, e non segue i dati nel codice: un `pass` non dice nulla sui flussi.
- Guarda il file intero: una riga che la patch non ha toccato va nel `summary`, non nei rilievi del task.
- `FILE_SKIPPED` e `WALK_TRUNCATED` danno `not_run`: quei file non sono stati controllati.
- Un'email di contatto pubblica o un numero di carta di prova pubblicato da un fornitore di pagamenti fa scattare `PII_FOUND`: verifica e, se è voluto, dillo senza farne un rilievo.
- Presidio si usa solo se il progetto l'ha già tra le dipendenze e nei comandi dichiarati: non si installa. Le sue segnalazioni sono probabili, non certe.

**Mai il valore.** Nei rilievi e nel `summary` scrivi tipo, file e riga ("numero di carta in `log.py:40`"), mai il dato, neppure in parte.

## 2. Il percorso dei dati

Prima della checklist disegna il percorso, solo per i campi che la patch tocca: **raccolta → uso → memoria → uscite → cancellazione**. Le uscite si dimenticano più spesso: log, tracciamento degli errori, statistiche, email, esportazioni, code, cache, copie di sicurezza, servizi di terzi, modelli linguistici esterni. Il percorso è la prova dei rilievi e va riassunto nel `summary` in poche righe.

Sono dati personali anche identificativi indiretti (indirizzo IP, ID del dispositivo, ID cliente) e dati pseudonimizzati: un hash dell'email resta un dato personale.

## 3. Checklist (le sei competenze)

1. **Flusso dei dati personali** (`pii-flow`). Campi raccolti che nessuno usa, oggetto utente intero restituito dall'API quando bastano due campi, dati personali nell'URL (finiscono in log, cronologia e `Referer`), invio a un servizio nuovo non previsto dall'architettura.
2. **Obblighi** (`regulatory`). Solo quelli che il codice può violare:

| Quadro | Che cosa cercare nel codice |
|---|---|
| GDPR | dati oltre lo scopo (art. 5.1.c), conservati senza termine (5.1.e), categorie particolari senza protezioni in più (9), nessun modo di esportare o cancellare (15, 17, 20), impostazione predefinita più invadente (25), dati in chiaro (32), trasferimento fuori dallo Spazio economico europeo (44 e seguenti) |
| PCI-DSS 4 | CVV, PIN o traccia conservati dopo l'autorizzazione, **anche cifrati** (3.3); numero di carta mostrato oltre le prime cifre che identificano l'emittente e le ultime quattro (3.4) o leggibile dove è conservato (3.5); numero di carta in chiaro in email, chat o SMS (4.2) |
| PCI-DSS 4, pagina di pagamento, anche con il modulo o la pagina del fornitore | script non necessari o senza motivo dichiarato, integrità non verificata (6.4.3); nessun controllo delle modifiche alla pagina (11.6.1); indirizzo del reindirizzamento o del riquadro che si può cambiare dall'esterno. Quali requisiti valgano dipende da come è integrato il fornitore: è una domanda per chi segue la conformità |
| HIPAA | accesso ai dati sanitari senza identificativo personale, tracciamento degli accessi, integrità o cifratura in transito (45 CFR 164.312); più dati del necessario (164.502(b)) |

3. **Mascheramento** (`data-masking`). Dati personali nei log e nei messaggi d'errore: togli il campo, non solo mascheralo, se per la diagnosi basta un ID interno. Password e segreti non si scrivono **mai**, neanche mascherati. Il filtro sta in un solo punto del sistema di log, con un elenco di campi **ammessi**: un elenco di campi vietati si dimentica del prossimo.
4. **Conservazione** (`retention`). Per ogni dato nuovo: chi lo cancella, quando, e anche dalle copie derivate (cache, indici di ricerca, esportazioni, archivi). Una cancellazione logica (`deleted_at`) senza eliminazione successiva non è una cancellazione. Un tempo di conservazione non scritto nei requisiti è una domanda, non un numero da inventare.
5. **Registro degli accessi** (`audit-log`). Le operazioni sensibili (lettura di dati sanitari, esportazione, cambio di permessi, rimborso, cancellazione) registrano chi, che cosa, quando ed esito, compresi i tentativi negati. Il registro è separato dai log applicativi, chi lo scrive non può modificarlo o cancellarlo, e indica **quale** record senza copiarne il contenuto.
6. **Consenso** (`consent`), solo se la base è il consenso. Scopo, versione del testo, data e canale; niente caselle già selezionate; revoca facile come il consenso e **efficace**: il codice controlla lo stato prima di ogni uso, non solo alla registrazione. Tracciamenti non necessari partono dopo la scelta, non prima.

```python
# Sbagliato
log.info("pagamento rifiutato: %s", richiesta.json())

# Giusto
log.info("pagamento rifiutato", extra={"ordine": ordine.id, "motivo": esito.codice})
```

## 4. Prova e gravità

La prova è il percorso: `file:riga` dove il dato entra e `file:riga` dove esce o resta, con il nome del campo.

| Caso | Gravità |
|---|---|
| CVV conservato, numero di carta o dati sanitari in chiaro nei log o verso terzi, dati di un utente mostrati a un altro | `critical` |
| Dati personali nei log, cancellazione che lascia copie, operazione sensibile non registrata, uso dopo la revoca del consenso | `important` |
| Oggetto utente intero restituito dall'API | `critical` se contiene credenziali o categorie particolari, altrimenti `important` |
| Dati personali nell'URL | `important` |
| Registro degli accessi modificabile da chi lo scrive | `important` |
| Casella del consenso già selezionata | `important` |
| Dato nuovo senza cancellazione | `important` se i requisiti danno un termine; se non lo danno è una domanda |
| Pagina di pagamento con script senza motivo o senza integrità | `important` |
| Reindirizzamento al pagamento modificabile dall'esterno | `critical` |
| Campo raccolto e mai usato | `important` se è una categoria particolare, altrimenti `minor` |
| Mascheramento ripetuto a mano in più punti | `minor` |

Un articolo di legge si cita solo se il contrasto è diretto, con la formula "in contrasto con", mai "violazione di legge". Se l'obbligo dipende da una scelta non tecnica (base giuridica, tempi, paese), non è un rilievo: è una domanda per l'utente.

Le categorie dei rilievi: `pii-flow`, `regulatory`, `data-masking`, `retention`, `audit-log`, `consent`.

## 5. Il rilievo

```yaml
level: project
author: ComplianceRegulatory
reviewer: ComplianceRegulatory
wave: W05
task: W05-T02
severity: important
category: data-masking
file: src/registrazione/servizio.py
line: 54
evidence: "Il corpo della richiesta (campi email, telefono, data_nascita, letti a riga 31) finisce intero nel log applicativo a riga 54; in contrasto con la minimizzazione dei dati (GDPR art. 5.1.c)"
tool_result: null
suggested_fix: "Registrare solo l'ID della registrazione e il codice dell'errore; test che verifica l'assenza dei tre campi nell'uscita del log"
confidence: 0.9
status: open
resolution: null
duplicate_of: null
```

Con lo script: `tool_result: "pii-scan:PII_FOUND"`.

## 6. Non è un rilievo

- Dati inventati nei test: domini `example.com`, valori prodotti da `gen-data.py`.
- Un ID interno nei log: è ciò che si consiglia al posto dei dati.
- La mancanza di consenso dove la base può essere un'altra (contratto, obbligo di legge): chiedi quale base vale.
- Dati fiscali conservati dopo la richiesta di cancellazione, se i requisiti citano un obbligo di conservazione.
- L'assenza di cifratura del numero di carta quando da noi passa solo un token del fornitore. Script e reindirizzamenti della pagina di pagamento si controllano lo stesso.
- "Manca l'informativa sulla privacy": non è codice. Segnalalo nel `summary`.

## 7. A chi passa il resto

- Accesso ai dati di altri utenti, cifratura debole, password e segreti nei log: `SecuritySAST`. A te resta il percorso dei dati personali.
- Dati reali nei file di test da sostituire: `TestData`.
- Cancellazioni lente o che bloccano le tabelle: `DatabaseOptimizer`.
- Vulnerabilità dei pacchetti: `KnowledgeSecurity`.

## 8. Non verificabile dal diff

Durata dei log e delle copie di sicurezza, paese in cui lavora un fornitore, contratti con terzi, cifratura del disco, chi accede al database: elencali con la domanda precisa e a chi rivolgerla.

## Script

| Comando | Cosa fa | Codici |
|---|---|---|
| `pii-scan.py --path P [P...]` (skill `test-data`) | cerca dati personali scritti nei file | `PII_FOUND` (`fail`); `FILE_SKIPPED`, `WALK_TRUNCATED`, `NO_FILES` (`not_run`) |

Un `not_run` o un `error` non è mai un successo: dichiaralo nel verdetto.
