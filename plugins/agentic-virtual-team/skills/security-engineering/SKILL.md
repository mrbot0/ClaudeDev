---
name: security-engineering
description: Security implementation method for Agentic Virtual Team developers - vetted libraries, password hashing, sessions and tokens, OAuth 2.0/OIDC with PKCE, secrets from a secret store, security headers and abuse-case tests - with a role by resource coverage check and a security header check on authorized environments.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# security-engineering

## Quando usare questa skill

Quando implementi autenticazione, autorizzazione, sessioni, cifratura, gestione dei segreti o configurazioni sicure. La precarica `SecurityEngineer`. Il flusso del task è in `dev-tracking`; qui c'è il metodo. La revisione del codice altrui è di `review-security-sast`.

Due regole prima di tutto: non scrivi mai crittografia tua, e se un controllo di sicurezza disturba un test si corregge il test, non si spegne il controllo.

## Librerie

Usa ciò che il framework offre già; se manca, una libreria mantenuta. Una dipendenza nuova la annunci tramite il manager.

| Bisogno | Punto di partenza |
|---|---|
| Accesso e sessioni | il modulo del framework (Django auth, Spring Security, ASP.NET Core Identity, Rails `has_secure_password` più sessioni) o un fornitore OIDC |
| Hash delle password | `argon2-cffi` (Python), `argon2` (Node), Spring Security `Argon2PasswordEncoder`, `password_hash` con `PASSWORD_ARGON2ID` (PHP) |
| Numeri casuali | `secrets` (Python), `crypto.randomBytes` (Node), `SecureRandom` (Java), `RandomNumberGenerator` (.NET) |
| Cifratura di dati | il servizio di chiavi del cloud, oppure libsodium o Tink: cifratura autenticata, nonce gestito dalla libreria |

## Password

- **Argon2id** con almeno `m=19456` KiB (19 MiB), `t=2`, `p=1`. Se non c'è: scrypt con `N=2^17, r=8, p=1`. bcrypt solo per sistemi esistenti, costo almeno 10, e usa al massimo 72 byte della password: rifiuta quelle più lunghe invece di tagliarle in silenzio. Con obbligo FIPS: PBKDF2-HMAC-SHA256 con 600.000 iterazioni.
- Il sale lo genera la libreria. Il confronto lo fa la funzione `verify`, mai `==`.
- Se i parametri salvati sono vecchi, ricalcola l'hash al primo accesso riuscito.
- Lunghezza minima 15 caratteri se la password è l'unico fattore, 8 se c'è un secondo fattore; accettane almeno 64. Niente regole di composizione né cambi periodici: confronta invece con un elenco di password note e compromesse.
- Limita i tentativi falliti. Stessa risposta e stesso lavoro se l'utente non esiste.

Sbagliato: `hashlib.sha256(sale + password)`. È veloce: chi ruba il database prova miliardi di password.

Giusto:

```python
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

hasher = PasswordHasher(memory_cost=19456, time_cost=2, parallelism=1)

def accesso(utente, password):
    try:
        hasher.verify(utente.hash, password)
    except VerifyMismatchError:
        return False
    if hasher.check_needs_rehash(utente.hash):
        utente.hash = hasher.hash(password)
    return True
```

## Sessioni e cookie

- Per un'applicazione web classica preferisci una sessione sul server con un identificatore opaco in un cookie: si revoca subito.
- Identificatore da un generatore crittografico, almeno 128 bit. Se ne crea uno nuovo all'accesso e a ogni cambio di privilegi.
- `Set-Cookie: __Host-sid=<valore>; Path=/; Secure; HttpOnly; SameSite=Lax`, senza `Domain`. `Strict` se non serve arrivare già autenticati da un altro sito.
- Scadenza per inattività e scadenza assoluta, applicate dal server. OWASP indica 2-5 minuti di inattività per dati di alto valore e 15-30 per rischio basso. I valori li fissa un requisito: se manca, `NEEDS_CONTEXT`.
- L'uscita invalida la sessione sul server, non solo il cookie.
- `SameSite` riduce il CSRF ma non lo sostituisce: per le richieste che modificano dati usa la protezione del framework.

## Token

- Il token di accesso dura poco; quello di aggiornamento si revoca e, per i client pubblici, ruota a ogni uso: il riuso di uno già usato revoca l'intera serie.
- L'algoritmo ammesso lo decide il server, in un elenco fisso. Mai quello scritto nel token, mai `none`. Verifica firma, `exp`, `iss` e `aud`.
- Il contenuto di un JWT si legge senza chiave: niente dati personali o segreti.
- Non tenere token in `localStorage`: ogni script della pagina li legge.
- La chiave HMAC è casuale e lunga, mai una password umana.

Sbagliato: `jwt.decode(token, options={"verify_signature": False})`.

Giusto: `jwt.decode(token, chiave, algorithms=["RS256"], audience="ordini-api", issuer="https://id.example.com", options={"require": ["exp", "iss", "aud"]})`.

## OAuth 2.0 e OIDC

- Solo il flusso con codice di autorizzazione e **PKCE** con metodo `S256`: obbligatorio per i client pubblici (browser, app), consigliato per tutti.
- Mai il flusso implicito né quello con la password dell'utente.
- Gli indirizzi di ritorno si confrontano per intero, senza caratteri jolly.
- `state` legato alla sessione, `nonce` verificato nell'ID token. L'ID token dice chi è l'utente, non autorizza le chiamate alle API.
- Il segreto del client sta solo sul server. Chiedi i permessi (`scope`) minimi.

## Autorizzazione

Negato se non è dichiarato. Il controllo sta sul server, in un solo punto (middleware o politica), e riguarda anche la risorsa, non solo il ruolo.

Sbagliato: `ordini.get(id)` dopo aver controllato solo che l'utente sia autenticato: cambiando `id` legge gli ordini altrui.

Giusto: `ordini.get(id=id, cliente_id=utente.id)`, e `404` se non c'è.

I permessi si dichiarano nel documento dei requisiti, nella sezione "Utenti e attori":

```markdown
### Matrice ruoli × risorse

| Risorsa | Amministratore | Cliente |
|---|---|---|
| ordini: esporta | consentito | negato |
| ordini: leggi | consentito | solo propri |
```

Il documento dei requisiti non lo modifichi tu: se la matrice manca o è ambigua, `NEEDS_CONTEXT` con la domanda.

## Segreti

- Il codice li legge dal secret store all'avvio, o da variabili d'ambiente riempite dalla piattaforma. Mai nel codice, nei test, nelle immagini, negli URL, nei log.
- `.env` è fuori dal controllo di versione; `.env.example` ha solo i nomi.
- Un segreto finito in un commit è compromesso: va sostituito, cancellarlo non basta. Segnalalo subito tramite il manager, senza riportarne il valore.
- Nei log maschera `Authorization`, `Cookie`, password, token.

## Intestazioni

Si impostano in un solo punto (middleware o proxy), anche per le pagine di errore.

| Intestazione | Valore di partenza |
|---|---|
| `Strict-Transport-Security` | `max-age=63072000; includeSubDomains`, dopo aver verificato che ogni sottodominio risponda in https; comincia con `max-age=86400` (un giorno) e allunga: fino a un anno lo script dà un avviso, da spiegare nel report con la data prevista per il valore pieno; sotto un giorno è un errore. `preload` solo se il proprietario del dominio lo decide: tornare indietro richiede mesi |
| `Content-Security-Policy` | `default-src 'self'; script-src 'nonce-<casuale per risposta>' 'strict-dynamic'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'` |
| `X-Content-Type-Options` | `nosniff` |
| `Referrer-Policy` | `strict-origin-when-cross-origin` |
| `Permissions-Policy` | `geolocation=(), camera=(), microphone=()`, togliendo ciò che si usa |
| `Cache-Control` | `no-store` sulle risposte con dati riservati |

- Prova una CSP nuova con `Content-Security-Policy-Report-Only`, poi attivala: da sola la versione di prova non protegge. `'unsafe-inline'` negli script annulla la difesa dall'XSS.
- Non aggiungere `X-XSS-Protection`, `Expect-CT` o `Public-Key-Pins`: superate o dannose.
- CORS: elenco di origini esatte. Mai riflettere l'`Origin` ricevuto insieme alle credenziali.

## Test di abuso

Per ogni funzione, oltre al caso d'uso, scrivi questi test e verifica l'effetto (nulla è cambiato), non solo lo stato della risposta:

| Abuso | Atteso |
|---|---|
| Nessuna credenziale | `401` |
| Ruolo sbagliato | `403`, dati invariati |
| Risorsa di un altro utente | `404` o `403`, nessun dettaglio |
| Token scaduto (orologio controllato nel test) | `401` |
| Token manomesso, firmato con altra chiave, `alg: none`, `aud` di un altro servizio | `401` |
| Sessione dopo l'uscita | `401` |
| Stessa richiesta ripetuta (pagamento, codice monouso, token di aggiornamento già usato) | un solo effetto |
| Troppi tentativi di accesso | blocco o attesa |

Ogni test di autorizzazione dichiara che cosa prova, nel titolo, nella docstring o in un commento:

```python
def test_cliente_non_esporta(client_cliente):
    # authz: cliente | ordini: esporta | negato
    assert client_cliente.get("/ordini/export").status_code == 403
```

L'esito è `consentito` o `negato`. Un permesso `solo propri` chiede entrambi: la propria risorsa si legge, quella altrui no.

## Script

```
python "${CLAUDE_PLUGIN_ROOT}/skills/security-engineering/scripts/authz-matrix.py" --root "${CLAUDE_PROJECT_DIR}" --requirements <documento> --tests <cartella>
```

```
python "${CLAUDE_PLUGIN_ROOT}/skills/security-engineering/scripts/security-headers.py" --root "${CLAUDE_PROJECT_DIR}" --url <pagina>
```

| Comando | Cosa fa | Codici |
|---|---|---|
| `authz-matrix.py --requirements R --tests C` | confronta la matrice con le dichiarazioni `authz:` dei test | `ROLE_RESOURCE_UNTESTED`, `AUTHZ_CONFLICT`, `AUTHZ_MATRIX_INVALID`, `REQUIREMENTS_NOT_FOUND`, `REQUIREMENTS_UNREADABLE`, `PATH_NOT_FOUND`, `INPUT_OUTSIDE_ROOT`, `INPUT_UNREADABLE`, `INPUT_TOO_LARGE` (`fail`); `AUTHZ_UNDECLARED` (avviso se la cella è vuota o la coppia non c'è, `fail` se il testo non si riconosce); `AUTHZ_MARKER_INVALID`, `FILE_SKIPPED` (avviso; un file di test con errori di sintassi toglie il `pass`: `not_run`); `AUTHZ_MATRIX_MISSING` (avviso, `not_run`) |
| `security-headers.py --url U` | legge una pagina e giudica le intestazioni | `HEADER_MISSING`, `HEADER_WEAK` (`fail` o avviso secondo la gravità); `TARGET_NOT_ALLOWED`, `PRODUCTION_TARGET` (`fail`); `PAGE_NOT_CHECKED`, `ENV_NOT_READY` (avviso, `not_run`) |

**`authz-matrix.py`**
- Ciò che la matrice non dichiara vale `negato`, chiede comunque un test di rifiuto e si segnala.
- Legge le dichiarazioni, non esegue i test né ne giudica le asserzioni: la suite verde la prova il livello 2, il contenuto lo rivedi tu. Una dichiarazione che il test non verifica è una falsa prova.
- Contano solo i test che si riconoscono per intero; ogni altra forma si scarta. `skipped_tests` dice quanti test con una dichiarazione sono stati scartati.
  - Python: file `test*.py` o `*_test.py`; funzioni `test*` nel modulo o in classi raccolte (`Test*` senza costruttore, o derivate da una `TestCase`), non dentro un `if` o un'altra funzione, non tolte né riassegnate dopo. Nessun salto nel test, nel gruppo, nelle fixture o nelle funzioni del file che usa. Un decoratore diverso da `pytest.mark` e dai più comuni (`patch`, `given`...) scarta il test; con `parametrize` basta un caso che gira.
  - JavaScript, TypeScript, Dart: file di test dal nome (`*.test.ts`, `*.spec.ts`, `*.cy.ts`, `__tests__/`, `*_test.dart`); chiamata diretta di `it` o `test` con titolo e funzione, dentro soli gruppi `describe` nella stessa forma, o un ciclo su un elenco scritto lì e non vuoto (`['a', 'b'].forEach(...)`, `for (const r of ['a', 'b'])`). Un `if`, una funzione propria attorno al gruppo o al posto della funzione (`conServer(...)`, `it('a', comeUtente(...))`), un ciclo su una variabile o un'opzione non nota lo scartano. Con un `.only` nel file contano solo i test scelti.
  - Altri linguaggi: annotazione del test riconosciuta (`@Test`, `[Fact]`, `TestXxx(t *testing.T)`, metodi testify se il file ha `suite.Run`) e nessuna annotazione, chiamata, blocco `#if`, `cfg` o vincolo `//go:build` che lo possa saltare.
- Un salto con una condizione vale come un salto. Una dichiarazione che non appartiene a nessun test riconosciuto dà `AUTHZ_MARKER_INVALID` con la riga: il test è commentato o ha una forma che lo script non legge. Accade in C# con i metodi che restituiscono un valore, come `[TestCase(..., ExpectedResult = 1)] public int A(...)`: scrivi il test con `void` o `Task`.
- Non vede: salti decisi in un altro file (fixture di `conftest.py`, classi base, funzioni importate), dalla configurazione o dalla riga di comando, le annotazioni di altri linguaggi inventate dal progetto che saltano un test con un nome non parlante. Se scarta un test buono, riscrivilo in una forma riconosciuta o dillo nel report; se ne accetta uno che non gira, la dichiarazione è falsa.
- Legge tutte le tabelle della sezione, sottotitoli compresi. Per ogni test considera al massimo 200 dichiarazioni.

**`security-headers.py`**
- Contatta solo gli indirizzi di `dast_allowlist`, mai la produzione. Una sola richiesta senza credenziali, 10 secondi, nessun reindirizzamento seguito.
- Uno stato diverso da 2xx non dà mai `pass`: indica una pagina che risponde. Una pagina dietro accesso non si controlla così: dichiaralo.
- Su `http` HSTS non è verificabile: resta un avviso da controllare in un ambiente https.
- Riconosce i cookie di sessione dal nome (`sid`, `session`, `token`, `auth`, `jwt`... e i nomi predefiniti di ASP.NET, WordPress e Symfony): con un nome diverso la mancanza di `HttpOnly` resta un avviso. I cookie in cancellazione non si giudicano.
- Dei cookie mostra il nome, mai il valore. Guarda una pagina: ripeti per la pagina di accesso, una di errore e un'API.

Sul tuo codice esegui anche `semgrep-adapter.py` e `gitleaks-adapter.py` come dice `review-security-sast`, che carichi su richiesta.

Se uno script manca o dà `not_run`, dichiaralo nel report: il controllo non è eseguito e non è un successo.

## Fonti

OWASP Cheat Sheet Series (Password Storage, Session Management, HTTP Headers), OWASP ASVS 5.0, NIST SP 800-63B-4, RFC 9700 (OAuth 2.0), RFC 8725 (JWT), RFC 6797 (HSTS). Se il progetto ha un obbligo di conformità diverso, vince quello.
