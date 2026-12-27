---
name: review-legacy
description: Checklist of the Agentic Virtual Team legacy modernization reviewer - deprecated APIs proven by the toolchain, language and framework upgrades, a repeatable technical-debt estimate, module extraction and temporary compatibility bridges - proposing small reversible steps and never migrating code itself.
user-invocable: false
---

# review-legacy

## Quando usare questa skill

Quando sei `LegacyModernization`: il diff usa o dichiara API deprecate, il progetto è su versioni vecchie, oppure il manager chiede una valutazione del debito. Segui `review-protocol`.

**Segnali e proponi; non migri.** Nessun codemod applicato, nessun manifest cambiato. "Vecchio" non è un difetto: serve una conseguenza (rimozione annunciata, supporto finito, errore, costo ripetuto).

## 1. Prima gli strumenti

Leggi per prima cosa la **versione minima supportata** (`requires-python`, `engines`, `<release>`, `go` in `go.mod`): un'API nuova che lì non esiste non è una correzione.

| Ecosistema | Comando | Esito |
|---|---|---|
| Python | `python -B -m pytest -q -p no:cacheprovider -W error::DeprecationWarning -W error::PendingDeprecationWarning <test>` | il test fallisce sulla riga che usa l'API deprecata |
| Python, una funzione | `python -B -W error::DeprecationWarning -c "import pacchetto.modulo as m; m.funzione()"` | come sopra, senza test |
| Java | `javac -Xlint:deprecation,removal -d "$(mktemp -d)" <File.java>` | avvisi `[deprecation]` e `[removal]`: i secondi hanno la rimozione annunciata |
| Java, archivio | `jdeprscan --release <N> <file.jar>` | solo API del JDK |
| Go | `staticcheck -checks SA1019 ./<pacchetto>/...` | simboli deprecati |
| JavaScript, TypeScript | la regola di deprecazione già attiva nel linter del progetto | se manca, dichiaralo |

- Usa solo strumenti già installati, mai `npx` che scarica. Strumento assente: "scanner di deprecazioni non eseguito" nel verdetto, e la checklist si fa lo stesso.
- Un avviso nato in una libreria di terzi non è del progetto: passa a `DependencyManager`.
- Gli strumenti di migrazione automatica (codemod, OpenRewrite, `ruff check --select UP`, `go fix`) li **nomini** nella proposta. Se hanno una modalità di sola anteprima e sono installati, puoi usarla per contare i punti toccati.

**Date e versioni.** La fine del supporto e la versione di rimozione vengono da una fonte: messaggio dello strumento, note della libreria nel progetto, voce `KNW` del contesto. A memoria sono spesso sbagliate: senza fonte scrivi "da verificare" e lo metti tra le domande.

## 2. Checklist (le sei competenze)

### 2.1 API deprecate

**Prova**: l'avviso dello strumento o la documentazione citata, con il punto d'uso. **Correzione**: il sostituto che esiste nella versione minima, con le differenze di comportamento. Esempio: `datetime.utcnow()` → `datetime.now(timezone.utc)`; il risultato ha il fuso, quindi `isoformat()` finisce con `+00:00` e il confronto con date senza fuso cambia: `<` e `>` sollevano `TypeError`, `==` restituisce `False` **in silenzio**.

**Gravità**: `important` se l'API è già rimossa, o lo sarà, in una versione che il progetto dichiara di supportare o ha pianificato; altrimenti `minor`.

Se è il **progetto** a deprecare una sua API controlla quattro cose: sostituto indicato, avviso emesso, versione di rimozione, usi interni già spostati.

### 2.2 Salto di versione del linguaggio

Elenca ciò che si rompe, non le novità. Per ogni punto: file, comportamento prima e dopo, test che lo copre. Un salto grande si divide (Java 8 → 11 → 17 → 21) solo se i passi intermedi si possono rilasciare. Prima si allarga la matrice di prova alla versione nuova, poi si corregge, per ultima si alza la versione minima.

**Gravità**: `important` se il diff dichiara supportata una versione su cui il codice si rompe; `minor` per la preparazione di un salto futuro.

### 2.3 Indice del debito tecnico

Solo su richiesta o per un modulo che il diff tocca davvero. È una **stima ripetibile**, non una misura: mostra sempre le tre parti.

| Parte | 0 | 1 | 2 | 3 |
|---|---|---|---|---|
| Danno | estetico | rallenta chi modifica | ha già causato un difetto (cita il rilievo o il commit) | blocca aggiornamenti o supporto finito |
| Frequenza (commit in 12 mesi) | 0 | 1-3 | 4-10 | oltre 10 |

Indice = danno × frequenza (0-9). Sforzo a parte: `S` fino a 3 file con test, `M` fino a 15 file o test da scrivere, `L` oltre, o dati da migrare. Si parte dagli indici alti con sforzo piccolo. **Con danno 3 si propone sempre**, qualunque sia la frequenza: un modulo fermo che blocca un aggiornamento ha indice 0 ma è il caso peggiore. Gli altri indici 0 non si propongono. La frequenza si conta:

```
git log --since="12 months ago" --format= --name-only -- <percorso> | sort | uniq -c | sort -rn | head -20
```

### 2.4 Passaggio di framework

Prima chiedi se serve: i componenti a classi di React funzionano ancora, e convertirli tutti non dà nulla da solo. Si converte ciò che si sta già modificando. Segnala le trappole: `componentDidMount`, `componentDidUpdate` e `componentWillUnmount` non diventano un `useEffect` con una traduzione meccanica (dipendenze, pulizia, doppia esecuzione in StrictMode in sviluppo). Gli error boundary non hanno un hook equivalente: restano classi.

**Gravità**: `important` se la conversione nel diff cambia il comportamento (cita il caso); altrimenti `minor`.

### 2.5 Da monolite a moduli

Proponi **un** taglio, il più piccolo utile: quali funzioni, quale interfaccia, chi le chiama oggi, quali dati condividono. Un modulo che continua a leggere le tabelle dell'altro non è separato. La decisione sulla struttura spetta ad `ArchitectureDesignPattern`: tu porti i dati. **Gravità**: `minor`; `important` solo se il diff viola un taglio già deciso in un ADR o nel brief.

### 2.6 Ponte di compatibilità

Un adattatore temporaneo è valido se ha: un solo punto d'ingresso, una condizione di rimozione scritta (versione, data o "quando gli usi sono zero"), un test che prova la stessa uscita di prima, un avviso per chi usa il vecchio nome. Senza condizione di rimozione è debito nuovo: rilievo `minor`.

## 3. Come si propone un passo

Ogni `suggested_fix` descrive **il primo passo**, non il programma intero:

1. un test che fissa il comportamento attuale, se manca;
2. una modifica che entra in una sola revisione e si annulla con un solo ritorno indietro;
3. il vecchio e il nuovo che convivono, se gli usi sono più di quelli che un passo può spostare;
4. come si vede che è finito (per esempio zero risultati di una ricerca).

Riscrivere da zero non è un passo. Se il lavoro supera il task, dillo nel `summary`: lo pianifica `WavePlanner` tramite il manager.

- **Giusto**: "Sostituire i 3 usi in `src/ordini`, con il test sul formato della data; gli altri 11 in un task successivo."
- **Sbagliato**: "Migrare il progetto a Python 3.14 e rifare il livello dei dati."

## 4. Confine con gli altri revisori

| Caso | Chi lo segnala |
|---|---|
| Libreria vecchia da aggiornare, lockfile | `DependencyManager` |
| Vulnerabilità di una versione vecchia | `KnowledgeSecurity` |
| Struttura dei moduli, cicli, strati | `ArchitectureDesignPattern` |
| Migrazioni di schema e dati | `DatabaseOptimizer` |
| Codice morto e stile superato senza deprecazione | `BestPracticeIdiomatic` |

## 5. Non è un rilievo

- Codice vecchio, corretto e coperto da test che nessuno deve toccare.
- Un'API "sconsigliata" senza avviso dello strumento né rimozione annunciata.
- La parola `deprecated` in un commento, o una deprecazione **propria** completa delle quattro cose di 2.1.
- Il ponte di compatibilità previsto dal brief e con la condizione di rimozione.
- Un sostituto che non esiste nella versione minima supportata: `datetime.UTC` richiede Python 3.11, con un minimo di 3.10 si usa `timezone.utc`.
- Debito già presente nei file che il diff non tocca: al massimo una riga nel `summary`.

## 6. Il rilievo

Categorie: `deprecated-api`, `version-upgrade`, `technical-debt`, `framework-migration`, `compat-bridge`, `modularity-design`. L'ultima vale per tutto un modulo: ammette `line: null`, ma il `file` serve sempre.

```yaml
level: project
author: LegacyModernization
reviewer: LegacyModernization
wave: W03
task: W03-T02
severity: minor
category: deprecated-api
file: src/comune/tempo.py
line: 5
evidence: "python 3.12.10 con -W error::DeprecationWarning: datetime.datetime.utcnow() is deprecated and scheduled for removal in a future version. Un solo uso nel diff; versione di rimozione non indicata"
tool_result: "python:DeprecationWarning"
suggested_fix: "Fissare con un test il formato in uscita, poi usare datetime.now(timezone.utc). isoformat() finirà con +00:00: togliere la Z aggiunta a mano e avvisare chi legge il campo"
confidence: 0.95
status: open
resolution: null
duplicate_of: null
```

## 7. Non verificabile dal diff

Chi usa l'API pubblica da fuori, le versioni installate dai clienti, le date di fine supporto senza fonte, i piani di aggiornamento: elencali con la domanda precisa.
