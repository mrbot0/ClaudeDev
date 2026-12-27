---
name: risk-register
description: How the Agentic Virtual Team keeps the project risk register - what counts as a risk, RSK entries with probability, impact, mitigation, plan B, owner and review date, a fixed score, escalation above the threshold and periodic review.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# risk-register

## Quando usare questa skill

In fase `piano`, a fine wave e quando un rilievo, un incidente o una decisione introduce un rischio. La precarica `RiskRegister`, proprietario di `rischi/`. Gli altri agenti propongono con `memory.py propose --area rischi`.

## 1. Che cosa è un rischio

Un evento **incerto** che, se accade, danneggia un obiettivo del progetto. Si scrive con causa, evento ed effetto.

- Giusto: "L'API dei pagamenti non ha un ambiente di prova stabile (causa): i test di integrazione possono fallire a caso (evento) e bloccare la wave 4 (effetto)".
- Sbagliato: "Problemi con i pagamenti".

| Se | Allora non è un rischio, è |
|---|---|
| è già successo | un problema: rilievo `FND` o task |
| è certo | un vincolo o un costo da mettere nel piano |
| manca una risposta | una domanda aperta per l'utente |
| vale per ogni progetto ("un server può rompersi") | rumore, finché non ha una causa qui |

Un registro utile ha di solito tra 5 e 15 rischi aperti. Con quaranta nessuno lo legge: unisci quelli con la stessa causa e la stessa mitigazione.

## 2. Dove cercarli

| `category` | Domande |
|---|---|
| `technology` | tecnologia nuova per il team, prima della 1.0, vicina a fine supporto? |
| `vendor` | servizio esterno senza ambiente di prova, con limiti, prezzi o termini che possono cambiare? |
| `schedule` | wave da cui dipendono tutte le altre, data esterna fissa? |
| `security` | minaccia accettata, controllo rimandato? |
| `data` | migrazione non reversibile, qualità della fonte sconosciuta, dati personali? |
| `people` | una sola persona conosce una parte, approvazioni che dipendono da un assente? |
| `cost` | costo che cresce con l'uso, stima senza fonte? |

Fonti: architettura e ADR, obiezioni di `DevilsAdvocate`, piano delle wave, rilievi `parked` o `deferred`, lezioni, decisioni con `reversible: false`.

## 3. Formato

```yaml
type: risk
author: RiskRegister
status: active
category: vendor              # technology | vendor | schedule | security | data | people | cost
description: "L'API dei pagamenti non ha un ambiente di prova stabile: i test possono bloccare la wave 4"
probability: 3                # intero da 1 a 5
impact: 4                     # intero da 1 a 5
mitigation: "Simulatore locale e test di contratto entro la wave 2"
plan_b: "Fornitore alternativo già valutato (DEC-0051)"
owner: IntegrationEngineer
review_by: 2026-10-24
evidence: ["DEC-0051"]
```

- **Mitigazione** e **piano B** sono diversi. La mitigazione si fa adesso e abbassa probabilità o impatto; il piano B si usa se il rischio si avvera. "Monitorare" non è né l'una né l'altro.
- Un piano B che nessuno ha verificato si scrive così: "da verificare entro <data>". Se non esiste, la riga dice che cosa si perde: "nessuno: si rinuncia a REQ-0031". Non lasciarla vuota: un segnaposto (`-`, `?`, `TBD`, solo "nessuno") vale come vuoto.
- `owner` è un solo agente del catalogo, o `user`: chi esegue la mitigazione, non chi ha trovato il rischio. "Il team" non è un responsabile.
- `review_by` cade prima del momento in cui il rischio può avverarsi: di norma la fine della wave in corso. Una data dopo il rilascio non serve.

## 4. Punteggio

`punteggio = probabilità × impatto`, da 1 a 25. Tu scegli i due valori, lo script fa il conto.

| Valore | Probabilità | Impatto |
|---|---|---|
| 1 | servirebbero più eventi insieme | si nota appena |
| 2 | improbabile in questo progetto | ore di lavoro |
| 3 | può accadere | una wave in ritardo o un requisito `Should` perso |
| 4 | probabile, ci sono già segnali | un requisito `Must` a rischio o un costo rilevante |
| 5 | quasi certo se non si agisce | rilascio fallito, dati persi o esposti |

- Valuta lo stato **di oggi**: una mitigazione pianificata non abbassa ancora nulla.
- Nel dubbio tra due valori scegli il più alto e scrivi che cosa lo abbasserebbe.
- Un impatto 5 con probabilità 1 o 2 resta sotto la soglia. Se riguarda dati persi, sicurezza o persone, portalo comunque al manager.
- Non ritoccare i valori per passare sotto la soglia. Ogni cambio ha il motivo nel corpo della voce, con la data.

Registra la voce; nasce `proposed`, con l'ID assegnato:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/team-protocol/scripts/memory.py" --root "${CLAUDE_PROJECT_DIR}" propose --area rischi --file <voce.yaml>
```

Sei il proprietario: controllala, riscrivila con `status: active` e salva il punteggio:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/risk-register/scripts/risk.py" --root "${CLAUDE_PROJECT_DIR}" score --id RSK-0001 --save
```

Senza `--save` il comando legge soltanto.

## 5. Escalation

```
python "${CLAUDE_PLUGIN_ROOT}/skills/risk-register/scripts/risk.py" --root "${CLAUDE_PROJECT_DIR}" top
```

Elenca i rischi aperti con punteggio **uguale o superiore** a `risk.escalation_score` (predefinito 12), dal più alto. Vanno tutti al manager, ognuno con: evento, punteggio, mitigazione e suo costo, piano B, decisione richiesta.

- **Accettare un rischio sopra la soglia tocca all'utente.** Tu non lo accetti, non lo chiudi e non lo abbassi per lui. Se l'utente lo accetta, scrivi `evidence: [APR-nnnn]` e una nuova `review_by`: resta aperto.
- `top` dà `pass` anche con rischi alti: `ABOVE_THRESHOLD` è un avviso. Leggi l'elenco, non solo l'esito.

## 6. Revisione

A fine wave e prima di un rilascio:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/risk-register/scripts/risk.py" --root "${CLAUDE_PROJECT_DIR}" stale
```

Per ogni rischio, scaduto o toccato dalla wave:

1. È accaduto? Diventa un problema: segnala al manager di attivare il piano B e chiudi la voce con il riferimento.
2. La mitigazione è fatta? Serve la prova (commit, test, decisione). Solo allora ricalcola.
3. Non può più accadere? `status: obsolete` con `obsolete_reason`. La voce non si cancella.
4. Altrimenti aggiorna i valori e metti una nuova `review_by`. Spostare solo la data due volte di fila vuol dire che nessuno se ne occupa: portalo al manager.

## Script

| Comando | Cosa fa | Codici |
|---|---|---|
| `risk.py score --id RSK-n [--save]` | punteggio di un rischio; con `--save` lo scrive nella voce, se è valida | `ID_NOT_FOUND` (`fail`); `SCORE_MISMATCH` (avviso: il valore scritto è diverso); `ARGS_INVALID` (`error`) |
| `risk.py top [--min-score N]` | rischi aperti dalla soglia in su | `ABOVE_THRESHOLD` (avviso); `NO_FILES` (avviso, `not_run`) |
| `risk.py stale` | rischi con la revisione passata; il giorno stesso è ancora in tempo | `REVIEW_OVERDUE` (`fail`); `NO_FILES` (avviso, `not_run`) |

In ogni comando un rischio senza descrizione, mitigazione, piano B, responsabile o data, o con un segnaposto al loro posto, dà `RISK_INCOMPLETE`; un valore fuori scala o una voce non valida `SCHEMA_INVALID`; una voce che non si legge `INPUT_TOO_LARGE` o `FILE_SKIPPED`. Sono errori: l'esito è `fail` e l'elenco dei rischi può essere incompleto. Una voce in una sottocartella di `rischi/` non si legge: `FILE_SKIPPED` come avviso, spostala. I controlli guardano se i campi ci sono, non se hanno senso: quello lo giudichi tu.

`not_run` con `NO_FILES` vuol dire registro vuoto, non progetto senza rischi. Se lo script manca, calcola il prodotto a mano e dichiaralo nel report.
