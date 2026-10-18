---
name: review-security-sast
description: Checklist of the Agentic Virtual Team static security reviewer - OWASP Top 10 and CWE issues, taint from source to sink, injection patterns, crypto and password hashing, authentication and authorization, input validation and leaked secrets - with Semgrep, CodeQL, Bandit and gitleaks run before the model's own analysis.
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

- Gli adattatori normalizzano anche l'esito di CodeQL e Bandit quando il progetto li usa.
- Un'occorrenza di gitleaks è un segreto: nel rilievo scrivi file, riga e tipo, **mai il valore**.
- Strumento non installato, adattatore mancante o `not_run`: dichiaralo nel verdetto ("analisi statica non eseguita"). La tua analisi resta valida ma ha `tool_result: null` e il verdetto lo dice.

## 2. Checklist (le sei competenze)

1. **Taint analysis**: segui l'input non fidato dalla fonte (parametri, header, body, file, variabili d'ambiente, risposte di servizi esterni) al punto sensibile (query, comando, percorso, risposta HTML, deserializzazione). Il passaggio per una funzione di validazione o di escape riconosciuta interrompe il percorso.
2. **Pattern di vulnerabilità**: SQL injection, XSS, path traversal, command injection, SSRF, deserializzazione non sicura, redirect aperti.
3. **Crittografia**: algoritmi deboli (MD5, SHA-1 per le password, ECB), chiavi o IV fissi, sale mancante, numeri casuali non sicuri. Per le password: bcrypt, scrypt o Argon2, non un SHA semplice.
4. **Autenticazione e autorizzazione**: verifica di JWT (firma, scadenza, algoritmo), flussi OAuth 2.0/OIDC, controlli RBAC mancanti sul percorso, accesso a risorse altrui (IDOR).
5. **Validazione dell'input**: lunghezze, tipi, liste di valori ammessi, parsing sicuro. Fidarsi del client non basta.
6. **Segreti**: chiavi API, token, password, stringhe di connessione scritte nel codice, nei test o nei file di configurazione versionati.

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
| `semgrep-adapter.py scan --diff <pacchetto>` | esegue Semgrep (o CodeQL/Bandit) sul diff e normalizza i risultati | `TOOL_NOT_INSTALLED`, `CHECK_FAILED` |
| `gitleaks-adapter.py scan --diff <pacchetto>` | cerca segreti nel diff e normalizza i risultati | `TOOL_NOT_INSTALLED`, `CHECK_FAILED` |

Entrambi sono in consegna nel piano 1C-4. Se mancano o danno `not_run`, dichiaralo nel verdetto: l'analisi statica non è stata eseguita e non è mai un successo.
