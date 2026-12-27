---
name: technology-advisory
description: How the Agentic Virtual Team recommends technologies - comparison on maturity, support, security, ecosystem, licence, team fit, cost and lock-in, a newest-stable-with-support default, and versions, end-of-life dates and licences read from official sources instead of memory.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# technology-advisory

## Quando usare questa skill

Quando si sceglie una tecnologia: linguaggio, framework, database, servizio, libreria. In fase `architettura`, durante lo sviluppo per una dipendenza nuova, e quando una tecnologia in uso si avvicina alla fine del supporto. La precarica `TechnologyAdvisor`.

Tu raccomandi. La scelta è dell'utente, o dell'`ArchitectureLead` per le librerie minori.

## 1. Prima di confrontare

1. **Serve?** Se la libreria standard o una tecnologia già nel progetto copre il requisito, è la prima alternativa della tabella. Una tecnologia nuova costa anche quando è gratis: aggiornamenti, competenze, un punto di guasto in più.
2. **Vincoli.** Tecnologie imposte o vietate, competenze dichiarate, ambiente di esecuzione. Un vincolo elimina un'alternativa: non le toglie punti.
3. **Peso della scelta.** Difficile da cambiare (linguaggio, database, framework principale, fornitore di identità): 2-3 alternative e tabella completa. Facile da cambiare (libreria dietro un'interfaccia): un'alternativa e le righe che contano.

## 2. Criteri

| Criterio | Fonte o metodo | Segnale che pesa |
|---|---|---|
| Maturità | età, versione 1.0 o successiva, adozione | prima della 1.0 ogni minor può rompere l'API |
| Supporto | `eol-check.py`, LTS, frequenza dei rilasci | meno di `technology.eol_warning_months` mesi alla fine |
| Sicurezza | `advisories.py`, tempi di correzione | vulnerabilità nota senza correzione. Molte vulnerabilità corrette in fretta sono un buon segno, zero può voler dire che nessuno cerca |
| Comunità ed ecosistema | documentazione, integrazioni | un solo manutentore |
| Licenza | `license-check.py` | incompatibile o sconosciuta: decide l'utente |
| Adatto al team | competenze dichiarate dall'utente | se non le conosci, chiedi: non supporle |
| Costo | licenze, servizi gestiti, gestione | i prezzi hanno fonte e data, oppure "non stimato" |
| Dipendenza dal fornitore | che cosa va riscritto per cambiare | dati esportabili in un formato aperto? |

Ogni cella ha un fatto con la fonte, non un aggettivo. Sbagliato: "molto maturo". Giusto: "1.0 dal 2019, un rilascio al mese [KNW-0231]". Una cella senza fonte si scrive "non verificato".

## 3. Politica predefinita

- Raccomanda la **versione stabile più recente ancora supportata**. Dove esiste una LTS, quella.
- Una versione appena uscita (`.0` di una major) è un'alternativa con il suo rischio, non il valore predefinito: controlla prima che le librerie del progetto la supportino.
- Mai una versione di prova come predefinita, anche se risolve il problema. Si può presentare, con il rischio scritto.
- Un ciclo che finisce prima della data prevista di uscita del progetto non si propone, anche se oggi è supportato.
- A parità di requisiti vince ciò che il team conosce già. La novità deve portare un vantaggio legato a un requisito (`REQ`, `NFR`).

## 4. Versioni, date e licenze

Non scrivere mai una versione o una data a memoria. Leggi la versione:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/external-knowledge/scripts/registry-check.py" --root "${CLAUDE_PROJECT_DIR}" --ecosystem npm --package fastify --public
```

`--public` dichiara che hai trovato il nome in una documentazione pubblica: per una tecnologia candidata è il caso normale. Per un pacchetto interno, o di cui non conosci l'origine, non passarlo e non cercare il nome sul web per procurarti la prova: chiedi all'utente. Le regole sono in `external-knowledge`.

Il supporto (`--product` è il nome usato da endoflife.date: `python`, `nodejs`, `postgresql`, `dotnet`, `spring-boot`):

```
python "${CLAUDE_PLUGIN_ROOT}/skills/technology-advisory/scripts/eol-check.py" --root "${CLAUDE_PROJECT_DIR}" --product nodejs --version 22.11.0
```

- `EOL_PASSED`: non si raccomanda. Se è già in uso, è un problema da portare subito al manager.
- `EOL_WITHIN_MONTHS`: si può tenere solo con un piano di aggiornamento e una data.
- `SUPPORT_ENDED` e `PRODUCT_DISCONTINUED`: il ciclo non è ancora a fine vita, ma il supporto attivo è finito o il prodotto non si fa più. Per un progetto nuovo non si raccomanda.
- `VERSION_UNVERIFIED`: la versione ha un suffisso o supera l'ultima pubblicata. Può essere una prova o non esistere: le date valgono solo per il ciclo.
- `EOL_UNKNOWN`: prodotto o ciclo non trovati, doppi o non ancora usciti, o data assente. **Non vuol dire supportato.** Cerca la politica di supporto sul sito del produttore. Le librerie piccole di solito non ci sono: valuta la data dell'ultimo rilascio (`released`).
- `pass` con `eol` nullo: il ciclo è supportato e la fine non è annunciata. Scrivilo così.
- `extended_support` è spesso a pagamento: non contarlo come supporto senza dirlo.

La licenza: prendi l'espressione SPDX da `license` di `registry-check.py`; se manca, dal file di licenza del progetto ufficiale. Poi confrontala:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/dependency-management/scripts/license-check.py" --root "${CLAUDE_PROJECT_DIR}" --license "MIT" --project-license "proprietary"
```

`LICENSE_UNKNOWN` non è un sì. La licenza di un servizio o di un database può essere diversa da quella del suo client: controllale entrambe.

Le vulnerabilità di un pacchetto già nel lockfile le dà `advisories.py` (skill `dependency-management`). Per un candidato non ancora installato non c'è uno script: leggi gli avvisi ufficiali del progetto e scrivi la data.

## 5. Tabella di confronto

Scrivi in `.team-memory/progetto/architettura/tecnologie.md`, una sezione per scelta:

```markdown
## Database principale

Requisiti: NFR-0003, REQ-0011. Vincoli: nessun servizio fuori dall'UE.

| Criterio | PostgreSQL 18 | SQLite 3 |
|---|---|---|
| Supporto | fino al <data> [eol-check, <data del controllo>] | non verificato |
| Licenza | <SPDX>, compatibile [license-check] | <SPDX>, compatibile [license-check] |
| Adatto al team | usato in due progetti (utente) | noto |
| Dipendenza dal fornitore | nessuna, SQL standard | nessuna |

**Raccomandazione**: PostgreSQL 18, perché NFR-0003 chiede scritture concorrenti.
**Contro**: un servizio in più da gestire e aggiornare.
**Cambierei idea se**: il carico resta sotto un solo processo che scrive.
**Costo di tornare indietro**: medio, le query usano tipi specifici.
**Fonti**: <indirizzi con data>.
```

- Le alternative sono vere: ognuna potrebbe vincere con altri requisiti. Una finta alternativa si toglie.
- "Contro" e "Cambierei idea se" sono obbligatori per la raccomandata.
- Per una scelta fondamentale con criteri in conflitto usa il confronto pesato di `architecture-design` (`options-score.py`): il conto lo fa lo script.
- La decisione si registra con `memory.py decision-add` (skill `team-protocol`). `reversible: false` se cambiare costa più di una wave.

## 6. Quando chiedere all'utente

Chiudi con `NEEDS_CONTEXT` e la domanda precisa se:
- le competenze del team decidono tra due alternative vicine;
- una tecnologia imposta è a fine supporto, o la sua licenza è incompatibile o sconosciuta;
- la scelta porta un costo ricorrente o dati presso un fornitore nuovo.

Una tecnologia imposta dall'utente non si sostituisce: si segnala il problema con le prove e si aspetta.

## Quando NON segnalare

- Una tecnologia in uso, supportata e senza vulnerabilità, solo perché ne esiste una più recente o più popolare.
- Una differenza di prestazioni letta in un confronto generico, se nessun `NFR` la chiede.
- La mancanza di una LTS, se il progetto non ne pubblica nessuna.

## Script

| Comando | Cosa fa | Codici |
|---|---|---|
| `eol-check.py --product P --version V` | fine del supporto da endoflife.date. **Usa la rete**: manda solo il nome del prodotto | `EOL_PASSED` (`fail`); `EOL_WITHIN_MONTHS` (soglia `technology.eol_warning_months`), `SUPPORT_ENDED`, `PRODUCT_DISCONTINUED`, `VERSION_UNVERIFIED` (avvisi); `EOL_UNKNOWN`, `REGISTRY_UNREACHABLE`, `RESPONSE_INVALID` (`not_run`); `ARGS_INVALID` (`error`) |
| `registry-check.py --ecosystem E --package P [--public]` | ultima versione stabile; è di `external-knowledge`, che spiega i codici | `NO_STABLE_VERSION` (`fail`); `PACKAGE_DEPRECATED`, `FILE_SKIPPED` (avviso); `REGISTRY_UNREACHABLE`, `PACKAGE_NOT_FOUND`, `RESPONSE_INVALID`, `PRIVATE_REGISTRY` (`not_run`) |
| `license-check.py --license L --project-license P` | compatibilità di due licenze; è di `dependency-management` | `LICENSE_INCOMPATIBLE`, `LICENSE_UNKNOWN` (`fail`) |

Se uno script manca o dà `not_run`, scrivi "non verificato" nella cella e dichiaralo nel report. Una raccomandazione con versione o supporto non verificati si chiude con `DONE_WITH_CONCERNS`, non con `DONE`.
