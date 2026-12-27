# ASP.NET Core

## Controller

```csharp
[ApiController]
[Route("v1/orders")]
[Authorize]
public class OrdersController(IOrders orders) : ControllerBase
{
    [HttpGet("{id:int}")]
    [ProducesResponseType<OrderOut>(200)]
    [ProducesResponseType<ProblemDetails>(404)]
    public async Task<ActionResult<OrderOut>> Get(int id, CancellationToken stop) =>
        OrderOut.From(await orders.Get(id, User.Id(), stop));
}
```

- `[ApiController]` risponde da solo `400` con `ValidationProblemDetails` se il modello non è valido. Senza, devi controllare `ModelState`.
- Un percorso che comincia con `/` in `[HttpGet("/x")]` ignora il `[Route]` della classe.
- Un vincolo come `{id:int}` che non corrisponde dà `404`, non `400`: controlla che cosa dice il contratto.
- Passa il `CancellationToken` fino al database: una richiesta abbandonata smette di lavorare.

## API minimali

```csharp
var orders = app.MapGroup("/v1/orders").RequireAuthorization();
orders.MapGet("/{id:int}", async (int id, IOrders service) =>
    await service.Find(id) is { } order ? Results.Ok(OrderOut.From(order)) : Results.Problem(statusCode: 404));
```

La validazione dei modelli non è automatica in ogni versione: controlla quella del progetto e scrivi un test con un corpo non valido.

## Errori

```csharp
builder.Services.AddProblemDetails();
builder.Services.AddExceptionHandler<DomainExceptionHandler>(); // da ASP.NET Core 8
app.UseExceptionHandler();
app.UseStatusCodePages(); // Problem Details anche per 404 e 405 senza corpo
```

```csharp
public async ValueTask<bool> TryHandleAsync(HttpContext http, Exception error, CancellationToken stop)
{
    if (error is not OrderClosedException) return false; // agli altri pensa il predefinito
    http.Response.StatusCode = 409;
    await http.Response.WriteAsJsonAsync(new ProblemDetails { Status = 409, Title = "Ordine chiuso" },
        options: null, contentType: "application/problem+json", cancellationToken: stop);
    return true;
}
```

Sbagliato: `Results.Problem(error.ToString())`: tipo dell'eccezione e traccia finiscono al cliente.

## Dati in ingresso

Ricevi un tipo di ingresso con i soli campi scrivibili, non l'entità di Entity Framework: con l'entità il cliente può impostare anche `OwnerId`.

## Test

```csharp
public class OrdersTests(WebApplicationFactory<Program> app) : IClassFixture<WebApplicationFactory<Program>>
{
    [Fact]
    public async Task Ordine_assente()
    {
        var response = await app.CreateClient().GetAsync("/v1/orders/999");
        Assert.Equal(HttpStatusCode.NotFound, response.StatusCode);
        Assert.Equal("application/problem+json", response.Content.Headers.ContentType?.MediaType);
    }
}
```

`WebApplicationFactory` esegue l'intera catena, middleware compresi. Sostituisci i servizi esterni con `ConfigureTestServices`.
