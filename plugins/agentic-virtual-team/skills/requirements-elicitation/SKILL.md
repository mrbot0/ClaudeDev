---
name: requirements-elicitation
description: Interview technique and requirements document template for the Agentic Virtual Team - rounds of grouped questions, hypotheses to confirm, REQ/NFR format, acceptance criteria, priorities and versioning.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# requirements-elicitation

## Quando usare questa skill

Nella fase `requisiti` di `new-project` e `feature`, quando devi intervistare l'utente e scrivere o aggiornare il documento dei requisiti. La usa `RequirementsElicitation`. Prima capisci, poi scrivi: un requisito si scrive quando lo scenario è chiaro; un'ipotesi si propone all'utente come ipotesi, mai come fatto.

## 1. Prima di chiedere

1. Leggi la fetta "requisiti" del pacchetto di contesto (`read-slice`, vedi `team-protocol`).
2. Leggi le domande già fatte da tutti gli agenti e riusa le risposte. Non ripetere mai una domanda.

```
python "${CLAUDE_PLUGIN_ROOT}/skills/context-intake/scripts/intake.py" --root "${CLAUDE_PROJECT_DIR}" asked --topic <tema>
```

3. Se il documento dei requisiti esiste già, leggilo: aggiorni quello, non lo riscrivi.

Le domande di contesto (cosa esiste, vincoli, dominio) sono di `ContextKnowledge`. Tu chiedi di cosa deve fare il software.

## 2. Come fare le domande

L'agente non parla con l'utente: restituisce il blocco di domande nel `summary` con stato `NEEDS_CONTEXT`. La sessione principale le pone e ti rilancia con le risposte. Ogni giro è un turno.

- Domande aperte e su scenari concreti ("raccontami l'ultima volta che...").
- Un tema per blocco.
- Dove il contesto suggerisce una risposta, proponi un'ipotesi da confermare invece di una domanda vaga.
- Al massimo `requirements.max_questions_per_turn` domande per turno (iniziale 7). Se sono di più, chiedi prima le bloccanti.
- Una frase per domanda, con un esempio di risposta utile.

## 3. Ordine dei temi

1. Obiettivi e misure di successo.
2. Utenti e attori.
3. Scenari principali.
4. Scenari di errore e limiti.
5. Requisiti non funzionali con valori.
6. Vincoli.
7. Fuori ambito.

Una richiesta molto piccola (`feature`) ha un solo turno con 3-5 domande e un aggiornamento mirato del documento esistente. Se i giri superano 3 senza convergere, segnalalo nel `summary`: il responsabile propone un prototipo o l'elenco dei punti da decidere.

## 4. Scrittura

- Il formato è nel modello `references/template-requisiti.md` (sezioni e campi obbligatori, in quest'ordine).
- Gli ID si prendono da `req-id.py next`: non inventarli. Il comando scrive il contatore degli ID e non collide con gli ID scritti a mano nel documento.
- Criteri di accettazione nella forma Dato/Quando/Allora, con valori concreti.
- Campo `Interfaccia` (`API`, `UI`, `nessuna`) in ogni requisito funzionale: dice come lo si usa. Il formato lo accetta anche vuoto, ma senza di esso `flow-check.py` non sa se serve un flusso; se non lo sai, è una domanda per l'utente.
- I termini di dominio si scrivono in corsivo e stanno nel Glossario.
- Priorità MoSCoW: `Must`, `Should`, `Could`, `Won't`. Le priorità le decide l'utente: se non le ha dette, scrivi lo stato `da chiarire` e chiedi.
- Fonti nel formato `[S:SRC-0007 p.12]`, solo di fonti che esistono.
- Stato: `bozza`, `da chiarire`, `approvato`, `rimosso`. Un requisito non si cancella: lo marchi `rimosso` con il motivo.
- Requisiti in conflitto tra due attori: scrivili entrambi con stato `da chiarire` e prepara una domanda di priorità per l'utente.

## 5. Requisiti non funzionali

Categorie: prestazioni, sicurezza, disponibilità, usabilità, accessibilità, privacy, manutenibilità, portabilità, conformità. Ogni NFR ha una misura con numero e unità e il metodo di verifica. Se l'utente risponde "non so", proponi un valore di riferimento motivato come ipotesi, marcato `da chiarire`. Esempi in `references/esempi-nfr.md`.

## 6. Versioni

A ogni approvazione dell'utente salva una nuova versione in `requisiti/versioni/vN.md` e produci il diff con `req-diff.py`. Il documento corrente è `requisiti/requisiti.md`.

## 7. Validazione

Dopo ogni scrittura esegui `req-doc.py validate` e correggi finché dà `pass`. Poi il documento passa a `RequirementsQuality`.

## Script

I comandi hanno questa forma:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/requirements-elicitation/scripts/req-doc.py" --root "${CLAUDE_PROJECT_DIR}" validate <requisiti.md>
```

```
python "${CLAUDE_PLUGIN_ROOT}/skills/requirements-elicitation/scripts/req-id.py" --root "${CLAUDE_PROJECT_DIR}" next REQ
```

```
python "${CLAUDE_PLUGIN_ROOT}/skills/requirements-elicitation/scripts/req-diff.py" --root "${CLAUDE_PROJECT_DIR}" <A> <B>
```

| Comando | Cosa fa | Codici |
|---|---|---|
| `req-doc.py validate <requisiti.md>` | esito con elenco dei problemi del documento | `SECTION_MISSING`, `SECTION_ORDER`, `ID_DUPLICATE`, `ID_FORMAT`, `NO_ACCEPTANCE_CRITERIA`, `NFR_NOT_MEASURABLE`, `NFR_NO_VERIFICATION` |
| `req-id.py next REQ\|NFR` | nuovo ID; scrive il contatore e lo porta oltre gli ID scritti a mano in `requisiti.md`, quindi non collide mai | `ARGS_INVALID` |
| `req-diff.py <A> <B>` | requisiti aggiunti, modificati (con i campi cambiati), rimossi; un requisito passato a `rimosso` conta come rimosso. Ogni argomento è `N` (`versioni/vN.md`), `corrente` (`requisiti.md`) o un percorso | `REQUIREMENTS_NOT_FOUND` |

`req-doc.py validate` richiede tutte le sezioni nell'ordine del modello, ID univoci e nel formato, ogni `REQ` con almeno un criterio di accettazione, ogni `NFR` con `Misura` che contiene un numero e un'unità e con `Come si verifica`.

Se uno script manca o restituisce `not_run`, dichiaralo nel report: il documento non è validato e non è mai un successo.

## Riferimenti

- `references/template-requisiti.md`: modello del documento dei requisiti.
- `references/domande-per-tema.md`: banca di domande per tema.
- `references/esempi-nfr.md`: esempi di requisiti non funzionali misurabili.
