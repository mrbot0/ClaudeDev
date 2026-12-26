# Agentic Virtual Team — Fase 1D: specifica v5.0.0

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** portare la specifica alla versione 5.0.0, allineata al nucleo costruito nei piani 1A-1C-5, chiudendo le lacune G1-G25.

**Architecture:** la specifica resta divisa come oggi (documento principale più i file 00-09). Ogni regola va nel file che già tratta l'argomento, scritta come norma e non come cronaca dei piani. Un test confronta specifica e codice, così le due cose non possono più divergere in silenzio.

**Tech Stack:** Markdown, Python ≥ 3.10, pytest.

**Spec:** `docs/specs/2026-10-17-software-engineering-team-design.md` e `docs/specs/agentic-virtual-team/`.

**Piani della fase 1:** 1A, 1B, 1C-1 … 1C-5 fatti (su `main` a `04ccc3f`); **1D questo piano**.

**Ordine successivo (deciso dall'utente il 2026-12-26):** dopo 1D si costruiscono tutti i 73 agenti mancanti (oggi 26 su 99), gruppo per gruppo; il piano 1E (progetto pilota, server MCP essenziali, profilo Ollama) viene dopo.

## Global Constraints

- Fonti delle decisioni: le sezioni "Decisioni di questo piano" e "Lacune" dei piani in `docs/superpowers/plans/`. Se un piano e il codice dicono cose diverse, **vale il codice** (`plugins/agentic-virtual-team/lib`, `skills/*/SKILL.md`): i piani sono stati corretti durante l'esecuzione. Ogni regola riportata si verifica nel codice prima di scriverla.
- Questo piano non cambia il comportamento del plugin. Un errore trovato nel codice si segnala nel report, non si corregge qui.
- Lingua italiana, stile della specifica esistente; nomi di file, codici e comandi alla lettera.
- Non si cancellano parti della specifica che descrivono agenti non ancora costruiti (fasi 2-4): restano come progetto.
- Le sigle dei piani (D3, E10, K7, G12, …) non compaiono nel testo normativo; compaiono solo nel registro delle lacune (Task 6).
- I numeri delle sezioni esistenti non cambiano (skill, agenti e piani li citano); le aggiunte vanno in coda o come sottosezioni nuove.
- Nessuna email né percorso personale nei file e nei commit.

## Review Focus

1. Regola presa da un piano ma poi cambiata da una correzione: la specifica deve dire ciò che fa il codice.
2. Due file della specifica che danno la stessa regola in modo diverso (00 contro il file di gruppo): un solo posto la definisce, l'altro rimanda.
3. Un codice nuovo aggiunto al codice in futuro: il test deve fallire e nominare codice e file.
4. Un parametro con valore diverso tra tabella e `defaults.py`: il test deve fallire, anche se la forma del numero cambia (`0.80` e `0.8` sono uguali).
5. Un agente o uno script descritto ma non costruito che sembra disponibile: lo stato della costruzione deve dirlo.

## Struttura dei file

| File | Lavoro |
|---|---|
| `plugins/agentic-virtual-team/tests/test_spec_sync.py` | nuovo: confronto specifica-codice |
| `docs/specs/agentic-virtual-team/00-formati-e-configurazione.md` | formati, codici, parametri, configurazione |
| `docs/specs/agentic-virtual-team/01-manager.md`, `02-contesto-conoscenza.md` | regole dei gruppi Manager e Contesto |
| `docs/specs/agentic-virtual-team/03-…md`, `04-architettura.md` | regole dei gruppi Prodotto e Architettura |
| `docs/specs/agentic-virtual-team/05-sviluppo.md`, `06-qualita.md` | regole dei gruppi Sviluppo e Qualità |
| `docs/specs/2026-10-17-software-engineering-team-design.md` | versione, stato della costruzione, registro delle lacune |

---

### Task 1: Test di allineamento

**Files:** Create `plugins/agentic-virtual-team/tests/test_spec_sync.py`

- [ ] **Step 1: scrivere i test** (se `docs/specs` manca, il modulo si salta: il plugin può essere distribuito senza la specifica)
  - `test_every_code_is_documented`: i codici sono le costanti `[A-Z][A-Z0-9_]+` passate come primo argomento a `Detail(...)` o `AvtError(...)` in `lib/` e `skills/`, lette con `ast`; ognuno compare tra apici inversi in un file di `docs/specs`. Il messaggio elenca `codice (file)`.
  - `test_parameters_match_defaults`: la tabella 12.2 del file 00 e `avt.defaults.DEFAULT_PARAMETERS` hanno le stesse chiavi (`models.weights.*` copre `models.weights.<x>`) e gli stessi valori, confrontati come numeri quando lo sono.
  - `test_every_script_is_documented`: ogni `skills/*/scripts/*.py` è nominato nella specifica.
  - `test_every_id_prefix_is_documented`: ogni prefisso di `avt.ids` compare nella sezione 1.2 del file 00.
  - `test_version_and_gaps`: il documento principale dichiara `**Versione:** 5.0.0` e il registro ha una riga per ogni lacuna da G1 a G25.
- [ ] **Step 2: eseguirli**. Atteso: falliscono tutti tranne eventualmente quello dei prefissi.

### Task 2: File 00

**Files:** Modify `00-formati-e-configurazione.md`

- [ ] 1.2 e 3: prefisso `RS` e formato della ricerca; ancore e grammatica delle citazioni; bozza `bozza-v<N>.md` e campi del pacchetto (G12); `supersedes`/`superseded_by` degli ADR.
- [ ] 4: campo facoltativo `Interfaccia` (G18), convenzione del corsivo per i termini di dominio (G16), ID nel formato ASCII.
- [ ] 5: ID dei task (`Wnn-Tnn`, `Wnn-<nome>`, ID di fase), righe del registro con `base=`, `files=`, `commits=`, `tests=`, citazione dei contratti nelle interfacce, formato del pacchetto di revisione.
- [ ] 7: percorsi in ingresso, tetti sulle dimensioni, stati ed esiti; nuova 7.4 **Catalogo dei codici**: tabelle per area (comuni, gruppi, strumenti) con codice, severità o stato, significato, e chi lo emette. Ci stanno tutti i codici che il test del Task 1 segnala.
- [ ] 8: `start` con scelta del modello, `cancel`, voci di `done`. 9: `checks.level1`-`level4`, voci `{name, command}`, `semgrep_rules`, `k6_script`, `cosign`, `dast_allowlist` (G23, G25). 10: condizioni `when`, `gate_when`, `stato/flusso.json`, profili del nucleo e agenti non installati (G2, G7). 11: significato delle chiavi di `match`.
- [ ] 12.2: `findings.near_line_distance`, `frontend.bundle_max_kb`, `requirements.duplicate_threshold` con minimo e massimo; costanti non calibrabili (lunghezza dei messaggi, soglie dell'OCR, categorie degli NFR) dichiarate tali (G13, G15, G20).
- [ ] `python3 -m pytest plugins/agentic-virtual-team/tests/test_spec_sync.py -k "code or parameters or prefix"` passa.

### Task 3: File 01 e 02

- [ ] 01: sessione principale e `--agent`; inizializzazione con `flow-profile.py init` (G1); gate di fase, ruling di salto, uscita della wave, gruppi e tipi ammessi nei piani, rilievi bloccanti; consumo dei token (`budget.py add`); esito di `requirements-gate` letto da `ProductLead` (G8b); chi scrive in bacheca; approvazioni con `reject`; agenti senza `Write`.
- [ ] 02: `mcp-health.py` controlla la configurazione, non la connessione (G10); intake con `--set` e `--item` (G11); fonti, archivi, librerie facoltative, completezza; controlli delle sintesi; indice, pacchetto, fette, delta; lezioni, diario, messaggi, metriche; script rimandati (G14).

### Task 4: File 03 e 04

- [ ] 03: `req-doc`, `req-id`, `req-diff`, `req-lint`, `req-coverage` (G15), `req-refs` (G16), `req-dup` (G20), con regole e codici.
- [ ] 04: formati del modello e legame con i requisiti (G17), `trace-matrix`, `api-trace` (G18), ADR, `options-score`, motori e regole di `openapi-lint` e `api-breaking`, contratti riconosciuti leggendone il contenuto.

### Task 5: File 05 e 06

- [ ] 05: `wave-validate`, `wave-graph`, `wave-size` (G19), `plan-drift`, `report-check`, induzione, guardrail (G22), `bundle-size`.
- [ ] 06: rilievi e duplicati, adattatori con sole regole locali (G23), buone pratiche e prova delle regole (G24), Playwright, livelli 2-4 e guardia di produzione (indirizzi in forma canonica), cache e parallelismo assenti nella fase 1 (G21: si decidono con le misure del progetto pilota).

### Task 6: Documento principale

- [ ] Intestazione: `**Versione:** 5.0.0`, data 2026-12-26, titolo e famiglia di plugin (G3).
- [ ] 5.6 e 15.2: i cinque revisori esistenti del nucleo stanno per ora in `agentic-virtual-team`; 7.1: agenti non nel nucleo segnalati e saltati (G4).
- [ ] 15.3: nuovo ordine di costruzione deciso dall'utente (agenti mancanti prima del progetto pilota).
- [ ] 13.2-13.3: livelli come realizzati; 13.5: i server MCP essenziali arrivano con 1E (G6).
- [ ] Nuova 15.4 **Stato della costruzione**: agenti, comandi, script e gruppi realizzati, segnaposto (G5), fasi successive, lavori rimandati (IPv6 che contiene IPv4, costo degli scalari YAML, lettore YAML unico, prove di FIFO e collegamenti su Linux e macOS).
- [ ] Nuova 15.5 **Registro delle lacune**: una riga per G1-G25 (compresa G8b) con esito (`chiusa`, `rimandata a <fase>`) e sezione che la risolve.

### Task 7: Chiusura

- [ ] `test_spec_sync.py` passa per intero; suite completa verde.
- [ ] Revisione indipendente: ogni regola riportata confrontata con il codice, contraddizioni tra file, rimandi a sezioni inesistenti.
