# Spring

## Rotte

```java
@RestController
@RequestMapping("/v1/orders")
class OrderController {
    @GetMapping("/{id}")
    OrderOut get(@PathVariable long id, @AuthenticationPrincipal Jwt user) {
        return OrderOut.from(orders.get(id, user.getSubject()));
    }

    @PostMapping
    ResponseEntity<OrderOut> create(@Valid @RequestBody OrderIn body) { ... }
}
```

- Restituisci un tipo di uscita, non l'entità JPA: l'entità espone ogni campo nuovo e può caricare relazioni durante la serializzazione.
- `server.servlet.context-path` aggiunge un prefisso a tutte le rotte: la versione sta in un posto solo.

## Validazione

```java
record OrderIn(@NotEmpty @Size(max = 100) List<@Valid ItemIn> items) {}
```

- Senza `@Valid` sul parametro i vincoli non si controllano.
- Serve `spring-boot-starter-validation`: senza un'implementazione le annotazioni non hanno effetto.
- `@Valid` non entra da solo negli oggetti annidati: va scritto anche sul campo.

## Errori

`ProblemDetail` è il tipo di Spring per RFC 9457.

```java
@RestControllerAdvice
class ApiErrors extends ResponseEntityExceptionHandler {
    @ExceptionHandler(OrderClosedException.class)
    ProblemDetail closed(OrderClosedException e) {
        ProblemDetail problem = ProblemDetail.forStatusAndDetail(HttpStatus.CONFLICT, "L'ordine è chiuso.");
        problem.setTitle("Ordine chiuso");
        return problem;
    }
}
```

- `ResponseEntityExceptionHandler` copre gli errori del framework (corpo illeggibile, metodo non ammesso) nello stesso formato. In alternativa `spring.mvc.problemdetails.enabled=true`.
- Per elencare i campi non validi ridefinisci `handleMethodArgumentNotValid`.

Sbagliato: `ProblemDetail.forStatusAndDetail(status, e.getMessage())` per ogni eccezione: porta fuori testi interni.

## Sicurezza

Nella configurazione della catena di filtri l'ultima regola è `anyRequest().authenticated()`. Gli errori `401` e `403` nascono nei filtri, prima del controller: `@RestControllerAdvice` non li vede, serve un `AuthenticationEntryPoint` e un `AccessDeniedHandler` che scrivono Problem Details.

## Test

```java
@WebMvcTest(OrderController.class)
class OrderControllerTest {
    @Test
    void ordineAssente() throws Exception {
        mvc.perform(get("/v1/orders/{id}", 999))
           .andExpect(status().isNotFound())
           .andExpect(content().contentType(MediaType.APPLICATION_PROBLEM_JSON));
    }
}
```

`MockMvc` non avvia un server: per filtri del contenitore, compressione o timeout serve un test con porta vera.
