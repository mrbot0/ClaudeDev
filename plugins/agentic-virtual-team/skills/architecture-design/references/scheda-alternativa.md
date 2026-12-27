# Scheda di un'alternativa

Una scheda per alternativa, nella proposta `progetto/architettura/proposta.md`. Le alternative devono essere realmente diverse e realistiche.

```markdown
## Alternativa <lettera> — <nome breve>

- **Idea in una frase:**
- **Componenti principali:** (nome, responsabilità, tag `pii` / `payments` / `security` / `hot_path`)
- **Flussi di dati:** (chi parla con chi, con quali dati)
- **Come soddisfa ogni scenario di qualità:**
  - <scenario 1>: ...
  - <scenario 2>: ...
- **Rischi:**
- **Complessità operativa:** (cosa va gestito, da chi)
- **Costo stimato:** (con la fonte della stima; "non stimato" se manca)
- **Dipendenza dai fornitori:** (cosa è difficile da spostare)
- **Segnali che la giustificano:** (volumi, team, vincoli)
```

## Valutazioni per `options-score.py`

Due file YAML, entrambi con una mappa alla radice.

`alternative.yaml`: la chiave `options` è una lista di alternative con `id` (unico), `name` e `ratings`, una mappa `criterio -> {value, reason}`. Il criterio è l'ID del requisito di qualità (per esempio `NFR-0004`). `value` è un intero da 1 a 5 (`4.0` vale 4; `true`/`false`, `3.5` e testo non valgono); `reason` è un testo non vuoto.

```yaml
# alternative.yaml
options:
  - id: A
    name: Monolite modulare
    ratings:
      NFR-0004: {value: 4, reason: "un solo processo, nessuna chiamata di rete nel percorso dell'elenco"}
      NFR-0007: {value: 3, reason: "un solo punto di guasto, mitigato da due repliche"}
  - id: B
    name: Servizi separati
    ratings:
      NFR-0004: {value: 3, reason: "una chiamata di rete in più per richiesta"}
      NFR-0007: {value: 5, reason: "guasto isolato per servizio"}
```

`pesi.yaml`: la chiave `weights` è una mappa `criterio -> peso`. I pesi sono numeri (non booleani) non negativi che sommano a 1 (tolleranza 0,001) e derivano dalle priorità dei requisiti collegati agli scenari.

```yaml
# pesi.yaml
weights:
  NFR-0004: 0.6
  NFR-0007: 0.4
```

Il punteggio di un'alternativa è la somma di peso × valore, arrotondata a 3 decimali (nell'esempio A 3,6 e B 3,8). L'uscita contiene `scores` (`id`, `name`, `score`, `contributions` per criterio) in ordine decrescente, a parità per `id`, e `best`: gli `id` col punteggio massimo, più d'uno in caso di parità.

| Codice | Quando | Stato |
|---|---|---|
| `WEIGHTS_NOT_NORMALIZED` | pesi che non sommano a 1, negativi o non numerici | `fail` |
| `RATING_WITHOUT_REASON` | valutazione con `reason` assente o vuota | `fail` |
| `RATING_INVALID` | `value` non intero tra 1 e 5, o valutazione non nella forma `{value, reason}` | `fail` |
| `RATING_MISSING` | criterio pesato senza valutazione in un'alternativa | `fail` |
| `RATING_UNWEIGHTED` | valutazione di un criterio non pesato: non conta nel punteggio | avviso |
| `INPUT_NOT_FOUND`, `INPUT_INVALID`, `INPUT_TOO_LARGE` | file assente; YAML non valido o struttura sbagliata; file oltre 5 MB o oltre 200.000 nodi | `fail` |

Con un problema `fail` non si calcola nessun punteggio (`scores` vuoto). Il punteggio è un aiuto alla discussione, non una decisione: la raccomandazione la motivi a parole e l'utente sceglie.
