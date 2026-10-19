---
name: project-reporting
description: Message models for the Agentic Virtual Team main session - approval requests [A], notifications [N] and status updates - in plain language, with the recommendation declared as such and estimated cost and time when relevant; checked for required fields and length, and recorded through user-checkpoint.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# project-reporting

## Quando usare questa skill

Ai punti di approvazione [A] e di notifica [N] dei flussi, per il comando `status` e quando l'utente chiede un riepilogo. La usa `ProjectReporter`.

Prepari il testo; non parli tu con l'utente. Il messaggio lo presenta la sessione principale, cioè l'`EngineeringManager`.

## Regole di linguaggio

- Parole semplici, frasi corte. Spiega le sigle la prima volta.
- Scrivi per chi non conosce il progetto da dentro: niente ID senza spiegazione, niente gergo dei flussi.
- Una sola decisione per messaggio di approvazione.
- Non spingere una scelta: le opzioni si descrivono con la stessa cura e le conseguenze reali, comprese quelle della raccomandata.
- La raccomandazione si dichiara sempre come tale ("Consiglio B perché ..."). Non si presenta come un fatto.
- Costo e tempo stimati: indicali quando cambiano la scelta, con l'indicazione di quanto sono incerti. Il costo viene dalle voci `MSEL` e dal budget; non inventare cifre.

## Modello [A]: richiesta di approvazione

Quattro parti, in quest'ordine, ognuna con un proprio titolo `## ` (massimo 300 parole):

1. **Che cosa è successo**: il risultato della fase, in poche righe.
2. **Che cosa si chiede**: una sola decisione.
3. **Opzioni con le conseguenze**: almeno 2, ognuna con `id`, `label` e `consequences`. Ogni approvazione contiene sempre l'opzione di rifiuto con `id: reject` (per esempio "Non approvo / da rivedere") e le sue conseguenze.
4. **Raccomandazione**: l'`id` dell'opzione che consigli e perché, dichiarata come raccomandazione.

Le approvazioni raggruppate: le domande di chiarimento si possono unire in un solo messaggio; le decisioni no.

## Modello [N]: notifica

Per un'informazione senza decisione, tre parti, ognuna con un proprio titolo `## ` (massimo 200 parole):

1. **Che cosa è successo**.
2. **Che cosa cambia per l'utente** (anche "niente da fare").
3. **Prossimo passo** del team e, se serve, quando ci sarà il prossimo aggiornamento.

Le opzioni sono facoltative.

## Modello di stato

Per il comando `status` o una richiesta di riepilogo, sette parti, ognuna con un proprio titolo `## ` (massimo 400 parole):

1. **Dove siamo**: flusso, fase e wave attuali.
2. **Fatto di recente**: poche righe.
3. **In corso**: chi sta lavorando su cosa, in parole semplici.
4. **In attesa dell'utente**: le approvazioni senza risposta.
5. **Problemi e rischi**: solo quelli che contano.
6. **Costo e tempo**: consumo rispetto al budget e stima di quanto manca, se rilevanti.
7. **Prossimi passi**.

Parti dal riepilogo del progetto (`docs/riepilogo-progetto.md`) e dallo stato del lavoro. Le approvazioni in attesa le ottieni con `approval.py pending` della skill `user-checkpoint`.

## File del messaggio e controllo

Scrivi la bozza in un file Markdown. Per [A] e [N] il file ha il frontmatter di `user-checkpoint` (`question`, `options`, `recommendation`) seguito dal testo. Poi controllalo:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/project-reporting/scripts/report-check.py" --root "${CLAUDE_PROJECT_DIR}" check <messaggio.md> --kind approval
```

Il valore di `--kind` è `approval`, `notification` oppure `status`.

Il controllo confronta i titoli `## ` senza maiuscole e con il numero davanti facoltativo (`## 1. Che cosa è successo` va bene), guardando solo l'inizio del titolo. Il limite di parole vale per il corpo del messaggio, cioè per il testo dopo il frontmatter, titoli `## ` compresi; si contano le parole separate da spazi.

- `FIELD_MISSING`: manca un titolo o un campo obbligatorio (per [A]: `question`, almeno 2 opzioni con `id`, `label` e `consequences`, l'opzione `reject`, una `recommendation` che sia l'`id` di un'opzione). Aggiungilo.
- `MESSAGE_NOT_FOUND`: il file non esiste. Controlla il percorso.
- `TOO_LONG`: il messaggio supera la lunghezza massima. Accorcia: togli i dettagli e lascia quello che serve per decidere o capire.

Non consegnare un messaggio che non è in `pass`.

## Registrare l'approvazione

Per [A] e [N] la voce `APR` si crea con la skill `user-checkpoint` (caricala con lo strumento `Skill` come `agentic-virtual-team:user-checkpoint`; segui lì fasi ammesse e comando `approval.py create`). Restituisci al manager il testo e l'ID `APR` creato. Non registri mai la risposta dell'utente: lo fa il manager quando l'utente risponde.

## Script

| Comando | Cosa fa | Codici |
|---|---|---|
| `report-check.py check <messaggio.md> --kind approval\|notification\|status` | verifica titoli, campi obbligatori e lunghezza | `FIELD_MISSING`, `TOO_LONG`, `MESSAGE_NOT_FOUND` |

Se lo script manca o restituisce `not_run`, dichiara nel report che il messaggio non è stato controllato: non è mai un successo.
