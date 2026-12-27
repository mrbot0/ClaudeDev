---
name: prototyping
description: How the Agentic Virtual Team builds throwaway prototypes of uncertain user flows - when one is worth it, size and time limits, visible PROTOTIPO label, separate folder, fake data, how to show it to the user, and feedback recorded per requirement. Prototype code never becomes production code.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# prototyping

## Quando usare questa skill

Quando un requisito resta incerto e vederlo costa meno che discuterne. La usa `Prototyping`. Un prototipo risponde a una domanda; il suo codice si butta.

| Serve | Non serve |
|---|---|
| l'utente dice "devo vederlo" | il requisito è chiaro e approvato |
| più di 3 turni di intervista senza convergenza | la domanda è tecnica (prestazioni, integrazione): è una prova, la chiede `ArchitectureLead` |
| due modi di fare lo stesso flusso, e la scelta cambia i requisiti | si decide solo un colore o un testo: basta il wireframe |
| un'interazione che il wireframe non mostra: trascinamento, passaggi guidati | "per portarsi avanti" con il frontend |

## 1. La domanda prima del codice

Scrivi in `prototipi/<nome>/LEGGIMI.md`, prima di tutto il resto:

```markdown
# PROTOTIPO: esportazione ordini
- **Domanda:** l'utente sceglie l'intervallo prima o dopo aver filtrato l'elenco?
- **Requisiti:** REQ-0012
- **Flusso:** FLW-01 (SCR-01, SCR-02)
- **Finto:** dati, tempi di risposta, accesso
- **Si butta quando:** REQ-0012 è approvato
```

Senza una domanda a cui l'utente possa rispondere, fermati con `NEEDS_CONTEXT`. Se i flussi di `UXDesign` mancano, disegna tu il minimo e dichiaralo: non sostituisce `flussi.md`.

## 2. Limiti

- Al massimo `prototyping.max_files` file (predefinito 15). `proto-smoke.py` avvisa oltre il limite: di solito vuol dire che le domande sono due, quindi due prototipi, o che stai costruendo il prodotto.
- Una sessione di lavoro. Se non basta, mostra ciò che c'è.
- La forma più semplice che risponde alla domanda: HTML statico con poco JavaScript, un file per schermata. Un framework solo se la domanda riguarda proprio un suo componente.
- Niente test, astrazioni, gestione completa degli errori. Fa eccezione l'errore che è parte della domanda.
- Accessibilità di base comunque: etichette, tastiera, contrasto. Un utente che non riesce a usarlo non può rispondere.

## 3. Cartella separata, dati finti

- Tutto in `prototipi/<nome>/`. Nessun file del prodotto importa da lì, e il prototipo non importa codice del prodotto né lo modifica.
- Nessun dato reale, nemmeno "solo per provare": nomi, email e importi si inventano. Usa domini riservati (`example.com`) e nomi evidentemente finti.
- Nessuna credenziale, nessuna chiamata a servizi veri: le risposte sono file JSON o costanti.
- Niente librerie da un CDN se bastano poche righe: il prototipo deve aprirsi senza rete.

## 4. Etichetta

Il **primo elemento di `<body>`** di ogni pagina è questo frammento, copiato lettera per lettera:

```html
<body>
  <div role="note" data-avt-prototype style="position:sticky;top:0;z-index:9999;padding:8px;background:#fde047;color:#111827;font-weight:700">PROTOTIPO: dati finti, non è il prodotto</div>
  <main>…</main>
</body>
```

- Lo script accetta solo questo, lì. Un testo diverso, un attributo in più o un elemento prima danno `LABEL_MISSING`, con il frammento da copiare nel messaggio.
- Con un framework mettilo nel file HTML di partenza (`index.html`), fuori dal contenitore dell'applicazione. Una pagina senza `<body>` scritto o con l'etichetta creata da JavaScript non passa.
- Resta un limite: un foglio di stile, uno script o un attributo di `<html>` e `<body>` possono nasconderla, e lo script non se ne accorge. **Guarda la pagina**, o uno screenshot, prima di mostrarla.

## 5. Prova di avvio

Prototipo statico, con `index.html`:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/prototyping/scripts/proto-smoke.py" --root "${CLAUDE_PROJECT_DIR}" --path prototipi/<nome>
```

Prototipo con un suo server: lo avvii tu, poi

```
python "${CLAUDE_PLUGIN_ROOT}/skills/prototyping/scripts/proto-smoke.py" --root "${CLAUDE_PROJECT_DIR}" --path prototipi/<nome> --url http://localhost:5173/
```

- Lo script **non esegue comandi** del prototipo. Senza `--url` serve la cartella su `127.0.0.1` per il tempo della prova, apre ogni pagina HTML e controlla che script, fogli di stile e immagini locali scritti nell'HTML rispondano, tenendo conto di `<base>`. Non segue i link tra le pagine, i file chiesti da JavaScript o dal CSS, i video e gli `iframe`.
- `node_modules` non si serve: un file preso da lì dà `PAGE_NOT_CHECKED`. Copialo nel prototipo.
- `--url` vale solo per `localhost`, `127.0.0.1` e `[::1]`. Prova quella pagina e i suoi file sulla stessa origine; un reindirizzamento non si segue: indica l'indirizzo finale. Se la cartella è vuota l'esito è `not_run`: niente dice che la pagina venga da lì.
- `pass` vuol dire "risponde ed è etichettato". Non dice che i pulsanti funzionano: prova il flusso prima di mostrarlo.
- Installare dipendenze chiede il permesso dell'utente. Il server avviato lo fermi tu alla fine.

## 6. Mostrarlo all'utente

Due modi, scelti dal manager con l'utente:

1. **Lo apre l'utente.** Dai il percorso di `index.html` o il comando di avvio, e l'elenco dei passi da provare.
2. **Screenshot.** Uno per schermata del flusso, con Playwright MCP chiesto "tramite il manager" (`mcp-usage`). Se manca, `npx playwright screenshot` quando Playwright è già nel progetto. Altrimenti dichiara che non ci sono.

Non parli con l'utente: le domande vanno nel `summary` con stato `NEEDS_CONTEXT`. Fanne 2-4, sul comportamento e non sul gusto:

- Giusto: "Dopo l'errore ti aspettavi di ritrovare le date che avevi scritto?"
- Sbagliato: "Ti piace?"

## 7. Feedback per requisito

Registra le parole dell'utente, non la tua interpretazione:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/prototyping/scripts/feedback.py" --root "${CLAUDE_PROJECT_DIR}" add --req REQ-0012 --text "voglio scegliere le date prima di vedere l'elenco"
python "${CLAUDE_PLUGIN_ROOT}/skills/prototyping/scripts/feedback.py" --root "${CLAUDE_PROJECT_DIR}" list --req REQ-0012
```

- Un commento per requisito. Se ne tocca due, registralo due volte.
- Un testo che comincia con `-` si scrive con l'uguale: `--text="-10% va mostrato"`.
- Un commento che non riguarda nessun requisito può essere un requisito nuovo: non forzarlo su un ID a caso, scrivilo nel `summary` per `RequirementsElicitation`.
- Il registro sta in `.team-memory/progetto/ux/feedback.jsonl`: sopravvive al prototipo.

Poi trasforma ogni commento, nel report, in una di queste tre cose:

| Commento | Diventa |
|---|---|
| conferma il requisito | "REQ-0012 confermato", con la citazione |
| lo cambia | proposta di modifica per `RequirementsElicitation` |
| apre un dubbio | una domanda precisa |

I requisiti non li modifichi tu. Il silenzio dell'utente non è una conferma.

## 8. Fine del prototipo

Il codice vero passa da wave, contratti, test e revisione, e si riscrive. "Copiamo il prototipo e lo sistemiamo" si rifiuta: porta con sé dati finti, errori ignorati e nessun test. Si riusano le decisioni: flussi, testi, stati. Proponi al manager quando eliminare la cartella; non la elimini da solo.

## Script

| Comando | Cosa fa | Codici |
|---|---|---|
| `proto-smoke.py --path prototipi/<nome> [--url U]` | risposta delle pagine ed etichetta | `START_FAILED`, `NOT_RESPONDING`, `LABEL_MISSING`, `TARGET_NOT_ALLOWED`, `PATH_NOT_FOUND`, `INPUT_OUTSIDE_ROOT`, `INPUT_UNREADABLE` (`fail`); `PROTOTYPE_TOO_LARGE` (avviso); `FILE_SKIPPED`, `WALK_TRUNCATED`, `PAGE_NOT_CHECKED`, `NO_FILES` (avviso, `not_run`); `ARGS_INVALID`, `PARAMETER_INVALID` (`error`) |
| `feedback.py add --req ID --text T [--requirements R]` | registra un commento su un requisito attivo | `REQ_NOT_FOUND`, `REQUIREMENTS_NOT_FOUND`, `INPUT_TOO_LARGE` (`fail`); `ARGS_INVALID` (testo vuoto o oltre 2000 caratteri), `STATE_CORRUPT`, `STATE_LOCKED` (`error`) |
| `feedback.py list [--req ID] [--requirements R]` | elenca i commenti, al massimo gli ultimi 1000 | `REQ_NOT_FOUND` (`fail`, se il documento dei requisiti c'è); `ARGS_INVALID` (ID scritto male), `STATE_CORRUPT` (`error`) |

Se uno script manca o dà `not_run`, dichiaralo nel report: non è un successo.
