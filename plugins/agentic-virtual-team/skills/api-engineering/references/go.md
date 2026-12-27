# Go

## Rotte con `net/http`

Da Go 1.22 `ServeMux` capisce metodo e parametri:

```go
mux := http.NewServeMux()
mux.HandleFunc("GET /v1/orders/{id}", api.getOrder)
mux.HandleFunc("POST /v1/orders", api.createOrder)

func (a *API) getOrder(w http.ResponseWriter, r *http.Request) {
    id, err := strconv.ParseInt(r.PathValue("id"), 10, 64)
    if err != nil {
        writeProblem(w, http.StatusBadRequest, "Identificativo non valido")
        return
    }
    order, err := a.orders.Get(r.Context(), id, userID(r))
    if err != nil {
        a.writeError(w, r, err)
        return
    }
    writeJSON(w, http.StatusOK, toOrderOut(order))
}
```

- Conta anche la versione in `go.mod`: con `go 1.21` o precedente `"GET /x"` non viene interpretato così.
- Un percorso che finisce con `/` accetta tutto ciò che sta sotto; per la sola radice scrivi `/{$}`.
- `GET` accetta anche `HEAD`.
- Con chi, gin ed echo il prefisso sta nel gruppo: `r.Route("/v1", ...)`, `r.Group("/v1")`.
- Dopo `writeProblem` serve sempre `return`: senza, l'handler continua e scrive due risposte.

## Validazione

```go
r.Body = http.MaxBytesReader(w, r.Body, 100<<10)
decoder := json.NewDecoder(r.Body)
decoder.DisallowUnknownFields()
var in OrderIn
if err := decoder.Decode(&in); err != nil { ... }
```

- `Decode` non distingue un campo assente da uno a zero: usa un puntatore se il contratto lo distingue, e poi controlla i valori a mano o con una libreria.
- `Decode` legge un solo valore: ciò che segue non dà errore se non lo controlli.

## Errori

```go
func writeProblem(w http.ResponseWriter, status int, title string) {
    w.Header().Set("Content-Type", "application/problem+json")
    w.WriteHeader(status) // le intestazioni vanno impostate prima
    json.NewEncoder(w).Encode(map[string]any{"type": "about:blank", "title": title, "status": status})
}

func (a *API) writeError(w http.ResponseWriter, r *http.Request, err error) {
    switch {
    case errors.Is(err, orders.ErrNotFound):
        writeProblem(w, http.StatusNotFound, "Ordine non trovato")
    case errors.Is(err, orders.ErrClosed):
        writeProblem(w, http.StatusConflict, "Ordine chiuso")
    default:
        a.log.ErrorContext(r.Context(), "errore imprevisto", "err", err)
        writeProblem(w, http.StatusInternalServerError, "Errore interno")
    }
}
```

Sbagliato: `http.Error(w, err.Error(), 500)`: testo semplice con dettagli interni.

## Server

`http.ListenAndServe` non ha timeout: crea `http.Server` con `ReadHeaderTimeout`, `ReadTimeout`, `WriteTimeout` e `IdleTimeout`.

## Test

```go
func TestOrdineAssente(t *testing.T) {
    rec := httptest.NewRecorder()
    newRouter(fakeOrders{}).ServeHTTP(rec, httptest.NewRequest("GET", "/v1/orders/999", nil))
    if rec.Code != http.StatusNotFound {
        t.Fatalf("stato %d", rec.Code)
    }
}
```

Chiama il router e non l'handler: così provi anche percorso, metodo e middleware.
