---
name: review-security-sast
description: Checklist of the Agentic Virtual Team static security reviewer - OWASP Top 10 and CWE issues, taint from source to sink, injection patterns, crypto and password hashing, authentication and authorization, input validation and leaked secrets - with Semgrep (local rules only) and gitleaks (secrets redacted) run before the model's own analysis.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# review-security-sast

## Quando usare questa skill

Quando sei `SecuritySAST` e revisioni codice: ogni patch, per ogni task e per la wave. Parti solo a codice della wave completato. Segui il procedimento di `review-protocol`; qui ci sono la checklist e gli strumenti.

## 1. Prima gli strumenti

Gira sul diff, mai sull'intero repository, e solo con gli strumenti adatti al linguaggio:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/review-security-sast/scripts/semgrep-adapter.py" --root "${CLAUDE_PROJECT_DIR}" scan --diff <pacchetto>
python "${CLAUDE_PLUGIN_ROOT}/skills/review-security-sast/scripts/gitleaks-adapter.py" --root "${CLAUDE_PROJECT_DIR}" scan --diff <pacchetto>
```

- Si controllano i file aggiunti o modificati del pacchetto, presi dall'albero di lavoro e copiati in una cartella temporanea (al massimo 10.000 file, 5 MB ciascuno, 50 MB in tutto): lo strumento gira lì. File cancellati, binari, fuori dalla radice, collegamenti, oltre i tetti, con lo stesso nome di un altro a meno delle maiuscole e le configurazioni degli strumenti del repository (`.semgrep.yml`, `.semgrepignore`, `.gitleaks.toml`, `.gitleaksignore`, `.git/`) non si copiano e danno `FILE_SKIPPED` (`warning`): citali nel verdetto come non controllati. Se il pacchetto ha solo file cancellati o binari l'esito è `pass` con `NO_FILES` (nulla da controllare); se tutto è stato saltato per sicurezza è `not_run`. Un catalogo delle buone pratiche presente ma illeggibile dà `RULES_UNAVAILABLE` (`warning`).
- **Regole Semgrep solo locali.** Valgono soltanto i file elencati in `checks.semgrep_rules` di `project.yaml` (percorsi relativi alla radice, dentro il progetto, non collegamenti) e le regole provate del catalogo delle buone pratiche (`check: mechanical`, `rule_tested: true`, vedi `review-best-practices`). Mai il registro online (`p/...`, `--config auto`, URL): nessuna richiesta di rete, metriche spente. Per aggiungere una regola scrivila in un file del progetto e dichiarala:
  ```yaml
  checks:
    semgrep_rules: [regole/semgrep/sql-injection.yml]
  ```
  Nessuna regola → `NO_RULES` (`not_run`); una voce che non è un file locale valido → `CONFIG_INVALID` (`error`); regole che Semgrep rifiuta → `RULES_INVALID` (`error`).
- **Il codice in revisione non zittisce i propri risultati.** Semgrep gira con `--disable-nosem` (i commenti `nosemgrep` non valgono) e `--no-git-ignore`; gitleaks con `--ignore-gitleaks-allow` (i commenti `gitleaks:allow` non valgono) e senza `GITLEAKS_CONFIG`/`GITLEAKS_CONFIG_TOML` dall'ambiente. `tools.semgrep` e `tools.gitleaks` di `project.yaml` possono dare solo il programma o la forma `[<interprete>, -m, <modulo>]`: opzioni proprie → `CONFIG_INVALID`.
- **Segreti mai mostrati.** gitleaks gira con `--redact` e l'adattatore non legge mai il valore del segreto: nel JSON ci sono solo regola, file e riga. Nel rilievo scrivi file, riga e tipo, **mai il valore**, neppure in parte.
- Ogni risultato dà `CHECK_FAILED` con `where` `<file>:<riga>` e messaggio `<regola>: <testo>`; `findings[]` (`rule`, `file`, `line`, `severity`, al massimo 1000) è pronto per `findings.py add` con `tool_result: "semgrep:<regola>"` o `"gitleaks:<regola>"`.
- Strumento non installato o `not_run`: dichiaralo nel verdetto ("analisi statica non eseguita"). La tua analisi resta valida ma ha `tool_result: null` e il verdetto lo dice. Un `error` (guasto, tempo scaduto, uscita illeggibile) non è mai un successo.

## 2. Checklist (le sei competenze)

1. **Taint analysis**: segui l'input non fidato dalla fonte (parametri, header, body, file, variabili d'ambiente, risposte di servizi esterni) al punto sensibile (query, comando, percorso, risposta HTML, deserializzazione). Il passaggio per una funzione di validazione o di escape riconosciuta interrompe il percorso.
2. **Pattern di vulnerabilità**: SQL injection, XSS, path traversal, command injection, SSRF, deserializzazione non sicura, redirect aperti.
3. **Crittografia**: algoritmi deboli (MD5, SHA-1 per le password, ECB), chiavi o IV fissi, sale mancante, numeri casuali non sicuri. Per le password: bcrypt, scrypt o Argon2, non un SHA semplice.
4. **Autenticazione e autorizzazione**: verifica di JWT (firma, scadenza, algoritmo), flussi OAuth 2.0/OIDC, controlli RBAC mancanti sul percorso, accesso a risorse altrui (IDOR).
5. **Validazione dell'input**: lunghezze, tipi, liste di valori ammessi, parsing sicuro. Fidarsi del client non basta.
6. **Segreti**: chiavi API, token, password, stringhe di connessione scritte nel codice, nei test o nei file di configurazione versionati.

**In più, per un componente che usa un modello di AI** (categoria `injection`): il testo di utenti, documenti e pagine entra nel prompt separato dalle istruzioni e trattato come dato; ciò che il modello risponde si convalida prima di usarlo in query, comandi, HTML o chiamate; un'azione con effetti (scrivere, spendere, inviare) ha un controllo nel codice, non una frase nel prompt; niente segreti né dati personali non necessari nel prompt. Il gruppo `injection` del set di valutazione deve coprire i casi nuovi.

Le categorie dei rilievi sono i nomi di questa lista (per esempio `injection`, `crypto`, `authz`, `input-validation`, `secrets`, `xss`, `path-traversal`).

## 3. Gravità tipica

- `critical`: vulnerabilità sfruttabile da input esterno (injection, bypass di autenticazione, segreto reale nel codice).
- `important`: debolezza reale con impatto limitato o che richiede condizioni particolari; controllo di autorizzazione mancante su un percorso secondario; mancanza di test di sicurezza su un caso richiesto.
- `minor`: miglioramenti di robustezza senza sfruttabilità.

Ogni rilievo ha nell'`evidence` il percorso dalla fonte al punto sensibile, oppure l'ID della regola dello strumento. La correzione suggerita è concreta (query parametrica, escape, algoritmo da usare), ma non la applichi tu.

## 4. Non verificabile dal diff

Una funzione di validazione definita in un file non modificato, una configurazione dell'ambiente, un middleware di autenticazione fuori dal diff: elencali come "non verificabile dal diff" con la domanda precisa.

## 5. Limiti

- Solo analisi statica: non esegui exploit né scansioni dinamiche (il DAST spetta a `DynamicSecurityTesting`).
- Nessun rilievo senza un percorso o una regola che lo provi: il "sembra pericoloso" non basta.
- Non riporti il valore dei segreti in nessun file né nel `summary`.

## Script

| Comando | Cosa fa | Codici |
|---|---|---|
| `semgrep-adapter.py scan --diff <pacchetto>` | esegue Semgrep con le sole regole locali sui file del pacchetto e normalizza i risultati | `CHECK_FAILED`, `NO_RULES`, `NO_FILES`, `FILE_SKIPPED`, `TOOL_NOT_INSTALLED`, `TOOL_TIMEOUT`, `TOOL_ERROR`, `RULES_INVALID`, `CONFIG_INVALID`, `DIFF_INVALID`, `PACKAGE_NOT_FOUND`, `INPUT_OUTSIDE_ROOT` e `INPUT_UNREADABLE` (`fail`: file fuori dalla radice, anche assoluto, o collegamento) |
| `gitleaks-adapter.py scan --diff <pacchetto>` | cerca segreti nei file del pacchetto (`--redact`) e normalizza i risultati senza i valori | `CHECK_FAILED`, `NO_FILES`, `FILE_SKIPPED`, `TOOL_NOT_INSTALLED`, `TOOL_TIMEOUT`, `TOOL_ERROR`, `DIFF_INVALID`, `PACKAGE_NOT_FOUND`, `INPUT_OUTSIDE_ROOT` e `INPUT_UNREADABLE` (`fail`: file fuori dalla radice, anche assoluto, o collegamento) |

Uscita: `status` `pass` (0), `fail` (1, risultati trovati), `error` (2), `not_run` (3); in più `files` (file controllati), `skipped` (file non controllati), `findings` e `findings_total` (risultati in tutto, anche oltre il tetto di 1000). Se danno `not_run` o `error`, dichiaralo nel verdetto: l'analisi statica non è stata eseguita e non è mai un successo.
