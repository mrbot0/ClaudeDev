# Resilienza delle chiamate esterne

## Timeout

| Client | Predefinito | Come si imposta |
|---|---|---|
| `requests` | nessun limite | `timeout=(3, 10)`: connessione, attesa tra due blocchi di dati |
| `httpx` | 5 secondi | `httpx.Client(timeout=10)`; `None` lo toglie |
| `urllib.request.urlopen` | nessun limite | `timeout=10` |
| `aiohttp` | 5 minuti in tutto | `aiohttp.ClientTimeout(total=10)` |
| `fetch` | dipende dall'ambiente, comunque lungo | `signal: AbortSignal.timeout(10_000)` |
| `axios` | nessun limite | `timeout: 10_000` |
| Go `http.Client` | nessun limite | `http.Client{Timeout: 10 * time.Second}` |

Il timeout di chi chiama deve superare la somma di quelli che ha dentro, ritentativi compresi: altrimenti il chiamante rinuncia mentre noi stiamo ancora ripetendo.

## Ritentativi

Sbagliato: senza limite, senza attesa, per qualunque errore.

```python
while True:
    try:
        return requests.post(url, json=body)
    except Exception:
        pass
```

Giusto: numero massimo, attesa crescente e casuale, solo errori temporanei, stessa chiave a ogni tentativo.

```python
TEMPORARY = {429, 502, 503, 504}

def charge(session: requests.Session, body: dict, key: str) -> dict:
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            response = session.post(URL, json=body, headers={"Idempotency-Key": key}, timeout=(3, 10))
        except (requests.ConnectionError, requests.Timeout) as error:
            if attempt == MAX_ATTEMPTS:
                raise OutcomeUnknown(key) from error
        else:
            if response.status_code not in TEMPORARY:
                response.raise_for_status()
                return response.json()
            if attempt == MAX_ATTEMPTS:
                raise ProviderUnavailable(response.status_code)
        time.sleep(random.uniform(0, min(30, 2 ** attempt)))
```

Con `Retry-After` aspetta almeno quel tempo. La parte casuale evita che tutti i client ripetano nello stesso istante.

```ts
async function withRetry<T>(call: () => Promise<T>, isTemporary: (e: unknown) => boolean): Promise<T> {
  for (let attempt = 1; ; attempt++) {
    try {
      return await call();
    } catch (error) {
      if (attempt >= MAX_ATTEMPTS || !isTemporary(error)) throw error;
      const wait = Math.random() * Math.min(30_000, 1000 * 2 ** attempt);
      await new Promise((resolve) => setTimeout(resolve, wait));
    }
  }
}
```

`fetch` non dà errore per `4xx` e `5xx`: dentro `call` controlla `response.ok`.

## Circuit breaker

Tre stati: **chiuso** (le chiamate passano, si contano gli errori), **aperto** (si fallisce subito per un tempo fissato), **semiaperto** (passa una sola chiamata di prova: se riesce si chiude, se fallisce si riapre).

- Contano gli errori del fornitore (timeout, `5xx`), non i `4xx` che dipendono da noi.
- Uno per fornitore, non uno per tutta l'applicazione.
- Usa una libreria già presente nel progetto; una nuova passa da `DependencyManager`.
- Decidi che cosa succede a circuito aperto: risposta ridotta, coda o errore chiaro.

## Idempotenza

La chiave si genera una volta per operazione di business e si salva prima della prima chiamata. Una chiave nuova a ogni tentativo non protegge da niente.

## Firma dei webhook

```python
def verify(raw: bytes, signature: str, timestamp: str, secret: bytes) -> None:
    if not timestamp.isdecimal() or abs(time.time() - int(timestamp)) > 300:
        raise InvalidWebhook("fuori tempo")
    expected = hmac.new(secret, timestamp.encode() + b"." + raw, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected.encode(), signature.encode()):
        raise InvalidWebhook("firma non valida")
```

- Il testo firmato e il formato cambiano per ogni fornitore: segui la sua documentazione o la sua libreria.
- Si firma il corpo **grezzo**: riserializzare il JSON cambia i byte.
- Confronto a tempo costante, mai `==`.
- Data controllata e identificativo dell'evento registrato: un messaggio firmato si può ripetere.
- Rispondi subito e lavora dopo, in coda: se superi il tempo del fornitore, ripete l'invio.

## Log

Registra fornitore, operazione, stato, durata, tentativo, identificativo di correlazione. Mai intestazioni di autorizzazione, corpi interi, dati di carte o indirizzi con token nella query.
