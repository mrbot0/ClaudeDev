# Modello del documento dei requisiti

File: `.team-memory/progetto/requisiti/requisiti.md`. Le versioni precedenti stanno in `requisiti/versioni/vN.md`.

## Sezioni obbligatorie, in quest'ordine

1. `Obiettivi e misure di successo`
2. `Utenti e attori`
3. `Scenari`
4. `Requisiti funzionali`
5. `Requisiti non funzionali`
6. `Vincoli`
7. `Fuori ambito`
8. `Glossario`
9. `Domande aperte`

## Requisito funzionale

```markdown
### REQ-0012 — Esportazione degli ordini in CSV
- **Priorità:** Must            <!-- Must | Should | Could | Won't -->
- **Attori:** amministratore
- **Descrizione:** L'amministratore può esportare gli ordini di un intervallo di date in un file CSV.
- **Criteri di accettazione:**
  - Dato un intervallo con 3 ordini, quando l'amministratore esporta, allora il file contiene 3 righe più l'intestazione.
  - Dato un intervallo senza ordini, quando esporta, allora riceve un file con la sola intestazione.
- **Interfaccia:** API          <!-- API | UI | nessuna: compilalo sempre -->
- **Fonti:** [S:SRC-0007 p.12]
- **Stato:** approvato           <!-- bozza | da chiarire | approvato | rimosso -->
```

## Requisito non funzionale

```markdown
### NFR-0004 — Tempo di risposta dell'elenco ordini
- **Categoria:** prestazioni     <!-- prestazioni | sicurezza | disponibilità | usabilità | accessibilità | privacy | manutenibilità | portabilità | conformità -->
- **Misura:** 95° percentile ≤ 300 ms con 50 utenti contemporanei
- **Come si verifica:** test di carico k6 in staging
- **Stato:** approvato
```

## Permessi (facoltativo, in "Utenti e attori")

```markdown
### Matrice ruoli × risorse

| Risorsa | Amministratore | Cliente |
|---|---|---|
| ordini: esporta | consentito | negato |
| ordini: leggi | consentito | solo propri |
```

Serve quando ci sono più ruoli: `SecurityEngineer` ne ricava i test di autorizzazione. Valori ammessi: `consentito`, `negato`, `solo propri`.

## Regole

- Gli ID hanno il formato `REQ-nnnn` e `NFR-nnnn` e si prendono da `req-id.py next`.
- Ogni `REQ` ha almeno un criterio di accettazione Dato/Quando/Allora con valori concreti.
- Ogni `NFR` ha una `Misura` con numero e unità, e `Come si verifica`.
- I termini di dominio si scrivono in corsivo (`*ordine*`) e stanno nel Glossario. Ogni voce del Glossario ha il termine in **grassetto**, non in corsivo: `- **Ordine**: richiesta di acquisto confermata dal cliente`.
- Il campo `Interfaccia` vale `API`, `UI` o `nessuna`. Compilalo sempre: senza, i controlli sui flussi e sui contratti non sanno che cosa aspettarsi.
- Un requisito rimosso resta nel documento con stato `rimosso` e il motivo.
- Gli ID compaiono nei test: `test_REQ_0012_export_empty_range` oppure `test('REQ-0012 export with empty range', ...)`. Nel codice, facoltativo, un commento `# REQ-0012` nel punto di ingresso della funzione. Sono riconosciute le forme `REQ-0012` e `REQ_0012`.
