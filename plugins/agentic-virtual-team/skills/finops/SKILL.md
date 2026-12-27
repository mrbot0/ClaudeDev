---
name: finops
description: How the Agentic Virtual Team estimates monthly cloud cost per environment, compares it before and after an infrastructure change, and proposes savings with their effect - sizing, commitments, spot, storage tiers, budgets and hidden costs - with a cost comparison script that refuses estimates that cannot be compared.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# finops

## Quando usare questa skill

Nella stima delle alternative di architettura, nel rilascio e a ogni modifica dell'infrastruttura come codice. La precarica `CloudCostFinOps`. Si propone soltanto: chi cambia le risorse è `InfrastructureProvisioning`.

## 1. Stima per ambiente

1. Una stima per ogni ambiente, con la stessa cartella ogni volta. Le somme tra ambienti si fanno nel rapporto, non nello script.
2. `infracost-adapter.py` (skill `cloud-platform`) manda dati a un servizio in rete: si esegue solo con un sì dell'utente scritto nel brief. Senza il sì, o senza lo strumento, stima a mano e dichiaralo.
3. Ai prezzi di listino aggiungi i consumi, che nel codice non ci sono: richieste, traffico, GB scritti nei log. Per ognuno scrivi quantità, fonte e prezzo unitario. Una quantità che nessuno conosce è una domanda, non un'ipotesi nascosta.
4. Ogni cifra porta valuta, periodo, ambiente, regione e data. Un prezzo ricordato a memoria è "da verificare": la pagina del provider si chiede tramite il manager.

Sbagliato: "circa 300 al mese". Giusto: "312,40 EUR al mese, staging, listino del 27/12/2026, senza traffico in uscita (non noto)".

Per confrontare due alternative di architettura usa una tabella con le stesse ipotesi di carico, a oggi e a 10 volte tanto: `cost-diff.py` serve per la stessa cartella prima e dopo, non per due progetti diversi.

## 2. Variazione di una modifica

Servono due risultati di `infracost-adapter.py` salvati in file, sulla **stessa cartella**, prima e dopo. Se quello di prima manca, si ricava dal commit di partenza senza toccare l'albero di lavoro:

```
mkdir -p .team-memory/stato/costi/base
git archive <commit di partenza> infra | tar -x -C .team-memory/stato/costi/base
```

Poi lo stesso comando due volte: per il "prima" con `--root` sulla copia, per il "dopo" sul progetto. Il percorso `--path` resta identico. Elimina la copia alla fine.

```
python "${CLAUDE_PLUGIN_ROOT}/skills/cloud-platform/scripts/infracost-adapter.py" --root "${CLAUDE_PROJECT_DIR}" --path <cartella dell'ambiente> > .team-memory/stato/costi/dopo.json
```

Come leggere l'esito:

- Oltre la soglia (`finops.alert_increase_percent`, predefinita 10%) è `COST_INCREASE`: non blocca da solo, ma chi approva deve vederlo. Scrivi quale risorsa lo causa, quale requisito lo giustifica, l'alternativa più economica.
- La percentuale da sola inganna. +40% su 5 euro si annota in una riga; +4% su 30.000 si spiega anche se è sotto soglia. Riporta sempre la differenza assoluta.
- Da un costo zero non c'è percentuale: ogni spesa nuova è `COST_INCREASE`.
- `COST_NOT_COMPARABLE` (stima parziale, valuta, cartella o periodo diversi) non è "nessun aumento". Rifai la stima mancante o dichiara il confronto non eseguito. Non convertire le valute a mano per farlo passare.

## 3. Risparmi: in che ordine

Dal più sicuro al più vincolante. Un impegno su una risorsa sovradimensionata blocca lo spreco per anni: prima si dimensiona.

| Passo | Quando conviene | Quando no |
|---|---|---|
| Togliere ciò che non serve | dischi scollegati, indirizzi liberi, ambienti di prova abbandonati | mai senza sapere di chi è: le etichette dicono a chi chiedere |
| Spegnere fuori orario | sviluppo e staging: 50 ore su 168 costano circa il 70% in meno sul calcolo | ambienti usati da prove notturne o da altri fusi; dischi e IP si pagano comunque |
| Ridimensionare | 95° percentile di CPU **e** memoria sotto il 40% per almeno 14 giorni, picchi mensili compresi | senza misure della memoria; carichi limitati da rete o disco |
| Archiviazione a livelli | oggetti letti meno di una volta al mese | oggetti piccoli o cancellati presto: si pagano transizione, dimensione minima e durata minima |
| Spot | lavori ripetibili che sopportano un'interruzione con breve preavviso | database, servizi con stato, capacità minima di un servizio |
| Impegni di 1 o 3 anni | uso costante da almeno 3 mesi; si copre la base, non il picco (60-80%) | architettura che può cambiare entro l'impegno. È una spesa vincolante: decide l'utente |

Ogni proposta ha: risparmio mensile stimato con le ipotesi, sforzo, rischio per gli NFR (disponibilità, latenza), come si torna indietro. Una proposta che peggiora un NFR lo dice nella prima riga. Sotto il costo del lavoro necessario a realizzarla in un anno, non proporla.

## 4. Costi nascosti

Quasi mai compaiono nella stima dal codice: controllali uno per uno e scrivi "non applicabile" o la cifra.

- **Traffico in uscita** verso Internet, tra regioni e tra zone. Un servizio che parla con un database in un'altra zona paga a ogni chiamata.
- **NAT gestito**: tariffa oraria più ogni GB. Il traffico verso l'archivio a oggetti si toglie dal NAT con un endpoint privato.
- **Log e metriche**: si paga l'ingestione più della conservazione. Livello `debug` in produzione, conservazione senza scadenza e metriche con etichette a molti valori sono i casi tipici.
- **Copie e istantanee** senza scadenza, versioni degli oggetti mai eliminate, caricamenti a parti incompleti.
- **Ambienti in più**: ogni ambiente ripete la quota fissa (bilanciatore, NAT, piano di controllo di Kubernetes).
- **Servizi gestiti al minimo**: repliche, nodi minimi, assistenza a pagamento.

## 5. Budget e avvisi

- Un budget per ambiente, dal primo giorno, scritto come codice da `InfrastructureProvisioning`: avvisi al 50%, 80% e 100% della spesa effettiva e al 100% di quella prevista.
- Un avviso ha un destinatario che può agire. Un budget avvisa, non ferma la spesa: dillo a chi lo approva.
- La spesa senza etichetta `cost-center` si misura. Oltre il 5% del totale le ripartizioni non sono affidabili.

## 6. Contenuto del rapporto

Per ambiente: totale mensile, valuta, data, che cosa manca. Poi: variazione e causa, costi nascosti, proposte ordinate per risparmio, prezzi da verificare, controlli non eseguiti. `BusinessEconomics` legge questi numeri: scrivi quali sono fissi e quali crescono con gli utenti.

## Script

```
python "${CLAUDE_PLUGIN_ROOT}/skills/finops/scripts/cost-diff.py" --root "${CLAUDE_PROJECT_DIR}" --before <prima.json> --after <dopo.json>
```

| Comando | Cosa fa | Codici |
|---|---|---|
| `cost-diff.py --before A --after B` | confronta due risultati di `infracost-adapter.py`; `difference`, `percent` (nullo da un costo zero) e `threshold_percent` nell'esito. Senza rete | `COST_INCREASE` (`fail`, oltre la soglia; la soglia esatta passa); `COST_NOT_COMPARABLE` (avviso, `not_run`); `INPUT_INVALID`, `INPUT_NOT_FOUND`, `INPUT_OUTSIDE_ROOT`, `INPUT_UNREADABLE`, `INPUT_TOO_LARGE` (`fail`); `ARGS_INVALID` (`error`, anche se i due file sono lo stesso), `CONFIG_INVALID` (`error`, soglia negativa o non finita) |

- L'ambiente si riconosce dalla cartella (`path`): lo script non sa quale stack o consumi hai dichiarato a infracost. Usa le stesse impostazioni nelle due stime.
- Si confronta solo l'importo mensile di listino: consumi, sconti e impegni restano fuori e vanno aggiunti nel rapporto.

Se uno script manca o dà `not_run`, dichiaralo nel report: il controllo non è eseguito e non è un successo.
