---
name: product-analytics
description: Measurement method of the Agentic Virtual Team product analyst - an event plan where every event answers a question and every property declares type and personal data status, consent treated as a requirement, and A/B experiments with hypothesis, single deciding metric, sample size and duration fixed before the start - with a validator for the plan and recorded events and a sample size calculator.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# product-analytics

## Quando usare questa skill

Quando un requisito chiede di misurare l'uso del prodotto o di provare una modifica con un esperimento A/B. La precarica `ProductAnalytics`. Il risultato è un **piano di misura**: il codice che manda gli eventi lo scrive lo sviluppatore del componente, partendo dal piano.

Non serve per i log tecnici e gli allarmi (`observability-sre`) né per i report sui dati del gestionale (`bi-reporting`). Se la domanda ha già risposta nel database (quanti ordini, quanti utenti attivi), non si aggiunge un evento: si fa una query. Un evento serve per ciò che il database non vede: passi abbandonati, ricerche senza risultato, errori mostrati.

## 1. Dalla domanda all'evento

1. Scrivi le domande, con il requisito e la decisione che ne dipende. "Se meno del 5% usa il filtro, lo togliamo" è una domanda; "vogliamo sapere come lo usano" no: chiedi quale scelta cambierebbe.
2. Per ogni domanda scegli il minor numero di eventi che la risolve. Un evento che non serve a nessuna domanda non entra nel piano.
3. Per ogni evento scrivi il **momento** esatto, e quante volte può partire.

| Punto | Sbagliato | Giusto |
|---|---|---|
| Momento | "quando l'utente compra" | "risposta positiva del server alla conferma, una volta per ordine" |
| Clic o fatto | evento al clic su "Paga" | evento all'esito; il clic è un altro evento, solo se una domanda riguarda chi non finisce |
| Nome | `click_btn_3`, `OrderCompleted` accanto a `ordine_pagato` | oggetto e azione al passato, un solo stile: `ordine_completato` |
| Varianti | `ordine_carta`, `ordine_bonifico` | un evento con la proprietà `metodo` |
| Valori | testo libero scritto dall'utente | un elenco chiuso in `values` |

- Un fatto che conta soldi o contratti si misura dal server: il browser può essere chiuso, bloccare lo script o ripetere l'invio.
- Un evento già in produzione non cambia significato: se il momento cambia, il nome è nuovo. Altrimenti la serie storica confronta due cose diverse.
- `question` e `when` non si riempiono per far passare lo script. Se non sai rispondere, l'evento va tolto o la domanda va all'utente.

## 2. Dati personali e consenso

Il consenso è un **requisito** del piano, come il tipo di una proprietà.

- Parti da zero proprietà e aggiungi solo quelle che servono alla domanda. Nome, email, telefono, indirizzo e testo libero non servono mai per misurare.
- Sono dati personali anche identificativi del dispositivo o del visitatore, indirizzo IP, posizione, ID cliente e l'hash di un'email: si dichiarano con `personal: true`.
- Ogni dato personale ha `purpose` (a che cosa serve, una sola finalità) e `consent` (la scelta dell'utente sotto cui parte, con lo stesso nome che ha nell'interfaccia). «Nessuno» o «da definire» sono errori: se `ComplianceRegulatory` ha risposto che il consenso non serve, scrivi chi l'ha detto e quando.
- Una proprietà di testo che si chiama `password`, `token`, `access_token` o `api_key` è sempre un errore: un segreto non va in un evento, nemmeno con un consenso. Un esito si scrive con `values` (`esito_password: [errata, scaduta]`) o come `boolean`. L'elenco dei nomi è chiuso: di un segreto con un nome qualsiasi si accorge solo il controllo degli eventi registrati, se il valore ne ha la forma.
- Un nome come `email`, `id_cliente` o `indirizzo_ip` con `personal: false` è un errore. Se davvero non riguarda una persona, scrivi perché in `not_personal_because` (`email_inviate`, un numero: "conta i messaggi, non dice a chi"): resta un avviso, che chi approva il piano rilegge. Lo stesso per un nome composto che parla di un ordine o di un listino (`id_ordine_cliente`: "identifica l'ordine"). Con `values` il motivo non serve: un elenco chiuso non contiene persone. Non è un modo per far passare lo script.
- Requisiti da scrivere nel piano per lo sviluppatore: nessun evento soggetto a consenso parte prima della scelta; un rifiuto o una revoca fermano l'invio subito, anche per gli eventi in coda; la scelta non condiziona l'uso del prodotto. Ognuno diventa un test.
- L'indirizzo della pagina è la fuga più comune: contiene email, codici di recupero, ricerche. Manda il nome della schermata o il percorso senza parametri: in una proprietà non personale `?x=` è un errore.
- Se il consenso serva o no per un certo dato, quale base si applichi e per quanto si conservi **non lo decidi tu**: chiedi "tramite il manager" il controllo di `ComplianceRegulatory`, e la scelta è dell'utente. Fino alla risposta la proprietà resta fuori dal piano. Non scrivere mai che il piano "è conforme".

## 3. Il piano degli eventi

Un file YAML, versionato con il codice. Salvo un altro percorso nel brief: `docs/misura/piano-eventi.yaml`.

```yaml
envelope:                      # ciò che parte con ogni evento, fuori da properties
  - {name: id_anonimo, type: string, required: true, personal: true, purpose: contare visitatori distinti, consent: statistiche}
events:
  - name: ordine_completato
    when: risposta positiva del server alla conferma, una volta per ordine
    question: quanti carrelli diventano ordini, e per quale valore?
    requirement: REQ-0031
    properties:
      - {name: valore, type: number, required: true, personal: false}
      - {name: metodo, type: string, required: true, personal: false, values: ["carta", "bonifico"]}
```

- `name`: come lo manda lo strumento, anche con `$` o `_` davanti (`$pageview`, `$ip`, `_ga`).
- `type`: `string`, `integer`, `number`, `boolean`, `timestamp` (ISO 8601 con fuso). Oggetti ed elenchi non ci sono: ogni loro campo è una proprietà (`context_ip`).
- `required` e `personal` si scrivono sempre: chi legge deve sapere che qualcuno ci ha pensato.
- `envelope` elenca anche ciò che lo strumento di analisi aggiunge da solo (identificativi, indirizzo IP, lingua): è la parte che si dimentica.
- Facoltativi: `description`, `not_personal_because` e, per un evento, `requirement`. Altre chiavi sono un errore.

```
python "${CLAUDE_PLUGIN_ROOT}/skills/product-analytics/scripts/event-schema.py" --root "${CLAUDE_PROJECT_DIR}" --plan docs/misura/piano-eventi.yaml
```

Quando lo sviluppatore ha finito, chiedi gli eventi registrati in un ambiente di prova con dati inventati ma con la forma giusta (`mario@example.com`, una carta di prova del fornitore di pagamenti), in JSONL: una riga per evento, `{"event": "...", "timestamp": "...", "properties": {...}}` più i campi di `envelope`. Ogni proprietà facoltativa va registrata almeno una volta.

Se lo strumento usa un altro formato si converte, **senza togliere nulla**: un campo tolto nasconde ciò che parte davvero. La conversione può:

- cambiare i nomi;
- appiattire oggetti ed elenchi: `context.ip` diventa `context_ip`; da un elenco di prodotti nascono `prodotti_id`, con tutti i valori in un testo, e una proprietà per ogni altro campo;
- riscrivere le date: `1796112000000` diventa `2026-12-01T08:00:00Z`.

```
python "${CLAUDE_PLUGIN_ROOT}/skills/product-analytics/scripts/event-schema.py" --root "${CLAUDE_PROJECT_DIR}" --plan docs/misura/piano-eventi.yaml --events eventi.jsonl
```

## 4. Esperimenti A/B

Prima di progettare un esperimento chiedi se serve. **Non serve** per correggere un errore, per un obbligo, per una modifica che si farà comunque, o se il traffico non basta: allora si rilascia a gradi e si guardano gli indicatori (`deployment-strategy`), oppure si parla con qualche utente.

La scheda si scrive e si approva **prima** dell'avvio:

| Voce | Regola |
|---|---|
| Ipotesi | "se (modifica), allora (metrica) sale o scende, perché (motivo)". Senza il motivo un esito negativo non insegna nulla |
| Metrica che decide | una. Le altre si guardano, ma non decidono. Se ne basta una qualunque tra più, si contano in `--metrics`; se devono vincere tutte, vedi sotto |
| Metriche da non peggiorare | due o tre, con la soglia (errori, tempi, resi, disdette) |
| Effetto minimo | il più piccolo per cui varrebbe la pena fare la modifica: lo dice chi decide, non lo script e non tu |
| Chi si divide | l'utente, non la visita o la pagina: la stessa persona vede sempre la stessa variante |
| Dimensione e durata | da `sample-size.py`, scritte nella scheda insieme al comando |
| Quando si chiude | alla dimensione prevista, a settimane intere |

```
python "${CLAUDE_PLUGIN_ROOT}/skills/product-analytics/scripts/sample-size.py" --root "${CLAUDE_PROJECT_DIR}" --metric proportion --baseline 0.10 --mde-relative 0.2 --daily 1200
```

Questo esempio (dal 10% al 12%, 1200 utenti nuovi al giorno) dà 3841 utenti per gruppo e 7 giorni. Per una media: `--metric mean --sd <deviazione standard misurata> --mde <differenza>`.

- `--baseline` e `--sd` vengono dai dati, con periodo e fonte. Se non ci sono, prima si misura e poi si progetta: non si stimano a occhio.
- `--daily` sono le unità **nuove** al giorno che arrivano al punto dell'esperimento, non le visite al sito.
- Durata oltre 8 settimane: l'esperimento non è fattibile. Proponi un effetto minimo più grande, una metrica più vicina alla modifica o nessun esperimento. Non ridurre `--power` per farlo entrare.
- Meno di una settimana: resta comunque una settimana intera, perché i giorni non si somigliano.
- Non si chiude prima perché "è già significativo": guardare ogni giorno e fermarsi al primo esito favorevole moltiplica i falsi positivi. Fanno eccezione i peggioramenti oltre la soglia delle metriche da non peggiorare.
- Prima di leggere l'esito controlla la divisione: con due gruppi uguali, 50.000 contro 51.500 non è un caso, è un errore di assegnazione, e il risultato non vale. La soglia, con A e B utenti nei due gruppi: differenza oltre 3,3 · √(A + B), cioè p < 0,001. Qui è 1051; 50.000 contro 50.900 può essere un caso.
- Medie con pochi valori enormi (spesa per utente): il numero dello script può non bastare. Fissa prima un tetto ai valori, o misura una proporzione ("ha comprato"). Kohavi e altri, *Seven Rules of Thumb for Web Site Experimenters*, KDD 2014, regola 7.
- "Nessuna differenza trovata" non vuol dire "sono uguali": vuol dire che l'effetto, se c'è, è probabilmente più piccolo di quello cercato.

## 5. Il piano di misura

Un documento breve, salvo altro percorso `docs/misura/piano-di-misura.md`: domande con requisito e decisione; eventi (rimando al file YAML); requisiti di consenso per lo sviluppatore; schede degli esperimenti; domande aperte; controlli non eseguiti. Chi implementa deve poter lavorare senza chiederti nulla.

## Script

| Comando | Cosa fa | Codici |
|---|---|---|
| `event-schema.py --plan P [--events E]` | controlla il piano e, se dati, gli eventi registrati contro il piano | `EVENT_INVALID`, `PII_FOUND`, `INPUT_INVALID`, `INPUT_NOT_FOUND`, `INPUT_OUTSIDE_ROOT`, `INPUT_UNREADABLE`, `INPUT_TOO_LARGE` (`fail`); `EVENT_NOT_SEEN`, `PROPERTY_NOT_SEEN`, `SECRET_SUSPECT`, `NO_SAMPLES` (avvisi, `not_run`); `NOT_PERSONAL_CLAIMED`, `PII_FOUND` in una proprietà dichiarata personale o con il motivo (avvisi) |
| `sample-size.py --metric M --mde D ...` | unità per gruppo, totale e durata | `ARGS_INVALID` (`error`, anche senza effetto minimo); `APPROXIMATION_INVALID` (avviso, `not_run`); `DURATION_UNKNOWN`, `DURATION_TOO_LONG` oltre 8 settimane (avvisi) |

**`event-schema.py`**
- `pass` senza `--events` riguarda solo il piano. Con `--events`, un evento o una proprietà facoltativa mai registrati danno `not_run`: fai provare anche quel percorso.
- Non vede se il consenso è stato chiesto prima dell'invio, né se l'evento parte nel momento giusto: servono i test dell'applicazione.
- `PII_FOUND` riconosce email, IBAN, codici fiscali, carte e telefoni italiani, anche in un numero o in un testo codificato (`%2540`), e un indirizzo IP se è tutto il valore. Conta anche `mario@example.com`: nella prova è inventato, in produzione è vero. Con `not_personal_because` un valore di sole cifre, o una versione come `10.0.2.15`, dà un avviso; un'email resta un errore.
- **Non riconosce** nomi, indirizzi, telefoni di altri paesi, codici con la cifra di controllo sbagliata e tutto ciò che è cifrato o in base64: le proprietà di testo libero le leggi tu.
- I valori non compaiono mai nei rilievi. File fino a 5 MiB: una registrazione di prova, non un'esportazione.

**`sample-size.py`**
- Due code, gruppi uguali. Proporzioni: test z con varianza comune, la formula di `power.prop.test` di R; prende la direzione che chiede più utenti. Medie: approssimazione normale con la correzione per il test t. Le formule sono in `lib/avt/samplesize.py`.
- Con più varianti o metriche divide alfa per il numero dei confronti (Bonferroni). Copre il caso in cui **basta una** metrica per decidere. Se devono vincere **tutte insieme** il numero è troppo piccolo: due metriche all'80% indipendenti vincono insieme solo nel 64% dei casi. Con k metriche lascia `--metrics 1` e chiedi a ciascuna `--power` 1 - 0,2/k (due: `0.9`).
- Calcola una metrica alla volta. Con più metriche che decidono si rifà per ognuna, con il suo `--baseline` o `--sd` e il suo effetto minimo, e vale il numero più grande.
- `APPROXIMATION_INVALID`: meno di 10 successi o insuccessi attesi in un gruppo, o meno di 30 unità per una media. Il numero non si usa: serve un test esatto con uno strumento statistico, o una metrica più frequente.
- I numeri si scrivono con il punto: `0.05`. `0,05` è un errore.

Se uno script manca o dà `not_run`, dichiaralo nel piano: il controllo non è eseguito e non è un successo. La lista delle sezioni 1, 2 e 4 si segue lo stesso.
