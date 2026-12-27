# Modello del file di una wave

File: `docs/waves/wave-03-ordini.md`. Il modello indicato in un task è solo una proposta: quello effettivo lo sceglie il sistema all'avvio.

`````markdown
---
schema_version: 1
type: wave
id: W03
name: ordini
depends_on: [W01, W02]
requirements: [REQ-0010, REQ-0011, REQ-0012]
max_parallel: 3
port_modules: [ordini]               # solo nel flusso port: moduli portati, [] se nessuno
status: planned                      # planned | in_progress | gate | done | blocked
---

## Obiettivo
Gestione degli ordini: creazione, elenco, esportazione.

## Riceve dalle wave precedenti
- `db.session.get_session() -> Session` (W01-T03)
- `auth.deps.require_role(role: str)` (W02-T01)

## Vincoli globali
(copiati da 00-indice.md)

## Focus di revisione
- Intervallo di date invertito nell'esportazione
- Ordini con importo zero

### W03-T02: Esportazione CSV
- **Agente:** BackendEngineer · **Complessità stimata:** 0.35 (sezione 15.3) · **Modello proposto:** sonnet
- **File:** crea `src/ordini/export.py`; modifica `src/ordini/router.py`; test `tests/ordini/test_export.py`
- **Interfacce:**
  - Usa: `get_session()` (W01-T03), `require_role("admin")` (W02-T01)
  - Produce: `export_orders(start: date, end: date) -> Iterator[str]`
- **Requisiti:** REQ-0012

- [ ] Passo 1: scrivere il test `test_REQ_0012_export_three_orders` (3 righe + intestazione)
- [ ] Passo 2: eseguirlo e verificare che fallisce
- [ ] Passo 3: implementare `export_orders` in `src/ordini/export.py`
- [ ] Passo 4: eseguire i test e verificare che passano
- [ ] Passo 5: commit

## Controllo di uscita
- tutti i test verdi; revisione dei task superata; sicurezza e bug hunting superati
- nessun rilievo critico o importante aperto
- requisiti REQ-0010..REQ-0012 coperti da test
`````

## Regole

- `status` parte da `planned`; lo cambia chi gestisce la wave, non il pianificatore.
- Ogni task ha: agente, complessità stimata, modello proposto, file (crea, modifica, test), blocco Interfacce (usa e produce con firme esatte), requisiti e passi.
- I passi TDD sono nell'ordine: test, esecuzione con esito negativo, implementazione, esecuzione con esito positivo, commit.
- Nel nome del test c'è l'ID del requisito (`test_REQ_0012_...`).
- Ogni task ha almeno un passo di test; ogni wave ha un controllo di uscita.
- Al massimo `wave.max_tasks` task di sviluppo per wave, con file disgiunti.
- Un task con cicli, ricorsioni o algoritmi su collezioni porta la nota "metodo di induzione" nella scheda.
