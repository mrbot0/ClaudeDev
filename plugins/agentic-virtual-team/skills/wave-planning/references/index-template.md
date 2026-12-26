# Modello dell'indice delle wave

File: `docs/waves/00-indice.md`. Il grafo delle dipendenze lo genera `wave-graph.py`: non scriverlo a mano.

````markdown
---
schema_version: 1
type: wave_index
architecture: [ADR-0003, ADR-0004]
requirements_version: 3
waves: [W01, W02, W03, W04]
critical_path: [W01, W02, W04]
---

## Vincoli globali
- Python 3.12, FastAPI, PostgreSQL 16 (da ADR-0003)
- Importi in centesimi interi (DEC-0044)

## Mappa dei file
| File | Responsabilità | Wave |
|---|---|---|

## Dipendenze tra wave
(grafo Mermaid generato da wave-graph.py)
````

## Regole

- `architecture` elenca gli ADR da cui nasce il piano; `requirements_version` è la versione dei requisiti approvati.
- `waves` elenca tutte le wave; `critical_path` il percorso critico calcolato.
- I vincoli globali si copiano alla lettera dai requisiti e dagli ADR, con l'ID della fonte.
- La mappa dei file ha una riga per file e una sola responsabilità per file.
- I file di wave stanno accanto all'indice: `docs/waves/wave-NN-<nome>.md`.
