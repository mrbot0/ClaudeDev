# Express e NestJS

## Express

```js
// orders.js
const router = express.Router();
router.get("/:id", requireUser, async (req, res) => {
  const order = await orders.get(parseId(req.params.id), req.user.id);
  res.json(toOrderOut(order));
});
export default router;

// app.js
app.use(express.json({ limit: "100kb" }));
app.use("/v1/orders", orders);
app.use((req, res) => problem(res, 404, "Risorsa non trovata"));
app.use(errorHandler); // sempre per ultimo
```

- **Errori asincroni**: in Express 5 una promessa rifiutata arriva da sola al gestore degli errori. In Express 4 no: la richiesta resta appesa. Lì serve `try { ... } catch (error) { next(error); }` o un involucro.
- Il gestore degli errori ha quattro parametri, anche se `next` non si usa: con tre Express lo tratta come un middleware normale.

```js
function problem(res, status, title, extra = {}) {
  res.status(status).type("application/problem+json")
    .send(JSON.stringify({ type: "about:blank", title, status, ...extra }));
}

function errorHandler(error, req, res, next) {
  if (res.headersSent) return next(error);
  if (error instanceof OrderClosed) return problem(res, 409, "Ordine chiuso");
  if (error.type === "entity.parse.failed") return problem(res, 400, "JSON non valido");
  req.log.error({ err: error }, "errore imprevisto");
  problem(res, 500, "Errore interno");
}
```

- Express non valida niente: usa uno schema (Zod, Ajv) su `params`, `query` e `body`. In `req.query` un parametro ripetuto è un array, non una stringa.

Sbagliato: `Order.update(req.body)`: il cliente sceglie quali campi scrivere.

## NestJS

```ts
@Controller("orders")
@UseGuards(AuthGuard)
export class OrdersController {
  @Get(":id")
  get(@Param("id", ParseIntPipe) id: number, @CurrentUser() user: User): Promise<OrderOut> {
    return this.orders.get(id, user.id);
  }
}

// main.ts
app.setGlobalPrefix("v1");
app.useGlobalPipes(new ValidationPipe({ whitelist: true, forbidNonWhitelisted: true, transform: true }));
app.useGlobalFilters(new ProblemFilter());
```

- `ValidationPipe` lavora sui decoratori di `class-validator` di una **classe**: con un'interfaccia o un tipo non controlla niente, perché a esecuzione non esistono.
- Senza `whitelist` i campi non previsti arrivano al servizio.
- Il formato predefinito degli errori non è Problem Details: serve un `ExceptionFilter`.
- Un oggetto annidato si valida solo con `@ValidateNested()` e `@Type(() => ItemIn)`.
- `@Get(":id")` dichiarata prima di `@Get("export")` cattura anche `export`: prima le rotte fisse.

## Test

```js
it("risponde 404 per un ordine assente", async () => {
  const response = await request(app).get("/v1/orders/999");
  expect(response.status).toBe(404);
  expect(response.type).toBe("application/problem+json");
});
```

In NestJS l'applicazione di prova (`Test.createTestingModule`) non passa da `main.ts`: applica lo stesso prefisso, le stesse pipe e gli stessi filtri con una funzione comune, altrimenti provi un'altra API.
