---
name: context-intake
description: Context questions of the Agentic Virtual Team - first turn with the list of material to ask for (documents, repositories, systems, read-only access, constraints, people, glossary), second turn on gaps and contradictions found in the sources; questions grouped by theme and answers saved so they are never asked twice.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# context-intake

## Quando usare questa skill

All'inizio di ogni flusso, quando devi chiedere all'utente il materiale e il contesto del progetto, e dopo la lettura dei documenti, quando restano lacune o contraddizioni. La usa `ContextKnowledge`.

Tu chiedi del contesto: cosa esiste, vincoli, dominio. Di cosa deve fare il software chiede `RequirementsElicitation`. Le domande di contesto non si ripetono: prima di chiedere controlla quelle già fatte.

## 1. Primo turno: lista di controllo

La lista dipende dal tipo di progetto. Leggila con lo script:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/context-intake/scripts/intake.py" --root "${CLAUDE_PROJECT_DIR}" checklist <tipo> --set
```

`--set` registra anche il tipo del progetto (serve a `missing` e a `record --item`). Ogni voce ha un ID (`comune-1`, `web-3`, ...).

Tipi con lista pronta: `web`, `mobile`, `porting`, `integrazione`, `dati`, `desktop` (vedi `## Riferimenti`). Per un tipo senza lista lo script dà `TYPE_UNKNOWN`: usa la lista generica qui sotto e dichiara il tipo non coperto.

Voci comuni a ogni tipo:

- documenti: specifiche, offerte, verbali, fogli di calcolo, presentazioni, normative di riferimento;
- repository e sistemi esistenti, ambienti;
- accessi in sola lettura;
- vincoli noti: budget, tempi, tecnologie imposte o vietate, infrastruttura esistente;
- persone e ruoli coinvolti, utenti finali;
- glossario del dominio.

Chiedi esplicitamente "tutto quello che hai sul progetto", comprese le email salvate. Se l'utente dice di non avere documenti, procedi con le sole risposte e dichiaralo nelle "Domande aperte" del pacchetto.

## 2. Formulazione

L'agente non parla con l'utente: restituisce il blocco di domande nel `summary` con stato `NEEDS_CONTEXT`. La sessione principale le pone e rilancia l'agente con le risposte.

- Raggruppa le domande per tema. Un solo blocco per turno.
- Una frase per domanda. Aggiungi un esempio di cosa può essere utile allegare.
- Rispetta il tetto di domande per turno, il parametro `requirements.max_questions_per_turn` (usato anche qui). Se le voci sono di più, chiedi prima le bloccanti e rimanda le altre al turno dopo.
- Prima di chiedere, leggi le domande già fatte da tutti gli agenti:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/context-intake/scripts/intake.py" --root "${CLAUDE_PROJECT_DIR}" asked --topic <tema>
```

## 3. Secondo turno: lacune e contraddizioni

Dopo che `DocumentSynthesis` ha consegnato le sintesi:

1. Elenca le voci attese senza risposta né documento:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/context-intake/scripts/intake.py" --root "${CLAUDE_PROJECT_DIR}" missing
```

2. Prendi dalla sintesi le contraddizioni tra fonti.
3. Per ogni lacuna e contraddizione scrivi una domanda mirata e cita le fonti, per esempio `[S:SRC-0007 p.12]` contro `[S:SRC-0003 Costi!B7]`.
4. Non scegliere tu tra fonti in contraddizione: presenta le due versioni e chiedi.

## 4. Salvare le risposte

Ogni risposta si salva, una voce per domanda, nella memoria di progetto (`contesto/intake/`):

```
python "${CLAUDE_PLUGIN_ROOT}/skills/context-intake/scripts/intake.py" --root "${CLAUDE_PROJECT_DIR}" record --question "<domanda>" --answer "<risposta>" --item <ID voce> --topic <tema> --agent <tuo nome>
```

`--item` lega la risposta a una voce della lista (così sparisce da `missing`); `--topic` serve a ritrovarla con `asked`; `--agent` è il tuo nome nel catalogo.

Una risposta che rimanda a un documento ("vedi SRC-0007") conta come risposta: registrala così, con il riferimento alla fonte, e non richiedere la stessa cosa.

Salva anche i "non so" e i "non c'è": servono a non richiedere la stessa cosa.

## 5. Coordinamento con RequirementsElicitation

- Le domande e le risposte di contesto stanno in `contesto/intake/` e `RequirementsElicitation` le legge prima di iniziare.
- Se un tema riguarda cosa deve fare il software, non chiederlo: passalo a `RequirementsElicitation`.
- Se `asked` mostra già la domanda, riusa la risposta.

## Script

| Comando | Cosa fa | Codici |
|---|---|---|
| `intake.py checklist <tipo> [--set]` | voci attese per il tipo di progetto; con `--set` registra il tipo | `TYPE_UNKNOWN` |
| `intake.py missing` | voci attese senza risposta né documento | `TYPE_NOT_SET` |
| `intake.py asked [--topic T]` | domande già fatte (da tutti gli agenti) con risposta | n/d |
| `intake.py record --question Q --answer A [--item ID] [--topic T] [--agent A]` | salva la voce di domanda e risposta | `TYPE_NOT_SET`, `ITEM_UNKNOWN`, `UNKNOWN_AGENT` |

`TYPE_NOT_SET` (stato `not_run`): il tipo non è stato registrato, esegui prima `checklist <tipo> --set`. Se lo script restituisce `not_run` o un errore, tieni elenco e risposte nel tuo report, dichiara che non sono state salvate con lo script e non presentarlo come riuscito.

## Riferimenti

- `references/checklist-web.md`
- `references/checklist-mobile.md`
- `references/checklist-porting.md`
- `references/checklist-integrazione.md`
- `references/checklist-dati.md`
- `references/checklist-desktop.md`
