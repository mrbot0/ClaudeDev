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

Le valutazioni vanno da 1 a 5 per ogni scenario di qualità. Ogni valutazione ha un motivo: senza motivo lo script dà `RATING_WITHOUT_REASON`. I pesi sommano a 1: altrimenti `WEIGHTS_NOT_NORMALIZED`. I pesi derivano dalle priorità dei requisiti collegati agli scenari.

Esempio indicativo del contenuto (se lo script indica un formato diverso, segui quello):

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

```yaml
# pesi.yaml
weights:
  NFR-0004: 0.6
  NFR-0007: 0.4
```

Il punteggio è un aiuto alla discussione, non una decisione: la raccomandazione la motivi a parole e l'utente sceglie.
