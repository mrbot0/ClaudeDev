---
schema_version: 1
type: wave_index
architecture: [ADR-0003, ADR-0004]
requirements_version: 3
waves: [W01, W02, W03]
critical_path: [W01, W02, W03]
---

## Vincoli globali
- Python 3.12, FastAPI, PostgreSQL 16 (da ADR-0003)
- Importi in centesimi interi (DEC-0044)

## Mappa dei file
| File | Responsabilità | Wave |
|---|---|---|

## Dipendenze tra wave
(grafo Mermaid generato da wave-graph.py)
