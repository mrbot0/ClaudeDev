# FastAPI

## Rotte e versione

```python
# orders.py
router = APIRouter(prefix="/orders", tags=["orders"])

@router.get("/{order_id}", response_model=OrderOut, operation_id="getOrder")
async def get_order(order_id: int, user: CurrentUser, service: Orders) -> Order:
    return await service.get(order_id, owner=user.id)

# main.py
app.include_router(orders.router, prefix="/v1")
```

- `response_model` filtra i campi in uscita: senza, un campo interno dell'entità finisce nella risposta.
- `/orders` e `/orders/` sono percorsi diversi: di norma il secondo risponde con un reindirizzamento. Scrivi il percorso come nel contratto.
- In una funzione `async def` una chiamata bloccante ferma tutto il processo: usa una libreria asincrona, oppure una funzione `def`, che FastAPI esegue in un thread.

## Validazione

```python
class OrderIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[ItemIn] = Field(min_length=1, max_length=100)

async def list_orders(limit: Annotated[int, Query(ge=1, le=100)] = 20): ...
```

Sbagliato: `body: dict` o `await request.json()` senza modello: nessuna validazione e nessuno schema.

## Errori

La validazione risponde con `422` e un formato proprio (`detail` come elenco). Se il contratto vuole Problem Details, registra i gestori:

```python
def problem(status: int, title: str, **extra) -> JSONResponse:
    return JSONResponse({"type": "about:blank", "title": title, "status": status, **extra},
                        status_code=status, media_type="application/problem+json")

@app.exception_handler(RequestValidationError)
async def invalid(request: Request, exc: RequestValidationError):
    errors = [{"field": ".".join(map(str, e["loc"])), "message": e["msg"]} for e in exc.errors()]
    return problem(422, "Richiesta non valida", errors=errors)

@app.exception_handler(OrderClosed)
async def closed(request: Request, exc: OrderClosed):
    return problem(409, "Ordine chiuso")
```

- `exc.errors()` contiene anche il valore ricevuto (`input`): non rimandarlo indietro intero.
- Registra anche `StarletteHTTPException`, altrimenti `404` e `405` del framework hanno un altro formato.

## Sicurezza

Metti l'autenticazione sul router, così una rotta nuova nasce protetta: `APIRouter(dependencies=[Depends(current_user)])`. I permessi stanno in una dipendenza per rotta, il proprietario nella query del servizio.

## Test

```python
def test_get_order_not_found(client: TestClient):
    response = client.get("/v1/orders/999")
    assert response.status_code == 404
    assert response.headers["content-type"] == "application/problem+json"
```

- `app.dependency_overrides` sostituisce utente e servizi; svuotalo a fine test.
- `TestClient(app)` usato con `with` esegue anche avvio e chiusura dell'applicazione.
- Confronta `app.openapi()` con il contratto: percorsi, metodi, stati.
