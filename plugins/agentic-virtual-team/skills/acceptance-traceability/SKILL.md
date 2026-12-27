---
name: acceptance-traceability
description: How the Agentic Virtual Team proves every requirement is built and tested - requirement IDs in test names, the requirement-to-code-to-test matrix built from JUnit results, doubtful tests that cite a requirement without checking its acceptance criterion, and gaps turned into tasks.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# acceptance-traceability

## Quando usare questa skill

Quando sei `AcceptanceTraceability`: nella fase `accettazione` e al controllo di uscita di una wave. La regola è una: **un requisito è coperto solo da un test eseguito e verde**. Un test saltato, fallito o senza esito non copre niente.

## 1. Gli ID nei test

L'ID sta **nel nome del test**, come `REQ-0012` o `REQ_0012`: così arriva anche nei risultati. Un esito verde copre il requisito se il suo nome, o quello del gruppo o della classe, contiene l'ID e lo stesso titolo si trova nei sorgenti dei test, nello stesso package o nella stessa cartella dell'esito. Se la parte fissa del titolo è solo l'ID, il nome (o un gruppo) deve cominciare con l'ID.

| Scrittura | Vale? |
|---|---|
| `def test_REQ_0012_intervallo_vuoto():`, `class TestREQ_0012:` | sì, anche se il test è ereditato |
| `test('REQ-0012 intervallo vuoto', ...)`, `describe('REQ-0012 esportazione', ...)`, anche con `.each`, `.skipIf`, `.runIf`, `%s` o `${...}` | sì |
| `@DisplayName("REQ-0012 ...")`, `[Fact(DisplayName = "REQ-0012 ...")]`, `t.Run("REQ-0012 ...", ...)`, tabelle, mappe e `fmt.Sprintf` in un `Test...` Go che chiama `.Run(` | sì |
| `# REQ-0012` attaccato sopra il test o nel suo corpo | solo se l'esito indica proprio quel test |
| `@pytest.mark.requirement("REQ-0012")`, `@Tag("REQ-0012")`, `[Trait("req", "REQ-0012")]` | come sopra |
| `# REQ-0012` in testa al file, o separato da una riga vuota | no: non dice quale test |
| `ordine = "REQ-0012"`, `parametrize`, `@ValueSource` | no: è un dato |
| un ID in un blocco di commento che contiene un test commentato | no: quel test non c'è più |
| `xfail` in ogni forma (anche con una condizione, in `pytest.param` o con un altro nome), `test.fail`, `it.fails`, `it.failing` | no: è verde quando il controllo fallisce. Basta un test così e l'ID non è coperto: l'esito è `saltato` |

Con l'ID in un commento o in un'annotazione, nome, file e classe dell'esito devono indicare un solo test, e le cartelle devono coincidere (in Java, Kotlin e C# vale anche il package o il namespace). Altrimenti il requisito resta `senza esito`: metti l'ID nel nome.

Un esito rosso conta sempre: basta che nel nome ci sia l'ID, anche tra i parametri, o che si chiami come un test che lo cita.

**I risultati devono essere più recenti dei test.** Se un file di risultati è più vecchio dell'ultima modifica ai sorgenti in `--tests`, i suoi esiti verdi non valgono (`RESULT_STALE`): rilancia i test. Conta la data dei file: un checkout può far sembrare vecchi risultati buoni, e anche allora si rilancia; copiare un vecchio file di risultati lo fa sembrare nuovo, quindi non farlo. Le modifiche al codice di prodotto non si vedono: rilancia i test anche dopo quelle.

Forme non riconosciute: titolo in una variabile o in un `forEach`, `$name` di `it.each`, `dynamicTest`, ID solo nel nome del file, `REQ_0012(...)` come titolo senza spazio (il requisito resta scoperto); un altro nome dato a `expectedFailure` con `import ... as` (non si vede che il test deve fallire: non usarlo).

Lo script riconosce i test in Python, JavaScript, TypeScript, Dart, Java, Kotlin, C#, Go, Rust, Swift, PHP e Scala.

## 2. Costruire la matrice

Servono i risultati in JUnit XML, prodotti **sul codice attuale, dopo l'ultima modifica ai test** (`pytest --junitxml=...`, `vitest --reporter=junit`, Surefire, `gotestsum --junitfile`). Quelli delle suite end-to-end sono in `.team-memory/stato/e2e/<suite>.xml`, lasciati da `e2e-run.py`. Quelli unitari non li lascia nessuno: lancia tu la suite del progetto, per esempio

```
python -m pytest --junitxml=.team-memory/stato/e2e/unitari.xml
```

e passa a `--results` tutti i file. Con i soli esiti end-to-end un requisito provato da un test unitario risulta scoperto. Il file resta in `stato/`: non entra in git.

```
python "${CLAUDE_PLUGIN_ROOT}/skills/acceptance-traceability/scripts/trace-tests.py" --root "${CLAUDE_PROJECT_DIR}" --requirements .team-memory/progetto/requisiti/requisiti.md --tests tests --results <esiti1.xml> <esiti2.xml>
```

1. Salva `matrix_md` così com'è in `.team-memory/progetto/accettazione/matrice.md`.
2. Riempi la colonna `Codice` con il file che realizza il requisito: cerca l'ID nel codice, poi la funzione usata dal test. Se non lo trovi, lascia `—`.
3. Non togliere righe e non cambiare le altre colonne, salvo i casi dubbi.

```markdown
| Requisito | Priorità | Codice | Test | Esito |
|---|---|---|---|---|
| REQ-0012 Esportazione CSV | Must | src/ordini/export.py | tests/test_export.py::test_REQ_0012_vuoto | coperto |
```

| Esito | Significato |
|---|---|
| `coperto` | almeno un test verde e nessuno rosso |
| `fallito` | almeno un test che lo cita è rosso, anche se altri sono verdi |
| `saltato` | lo citano solo test saltati o che devono fallire |
| `senza esito` | un test lo cita, ma nei risultati non c'è, non si riconosce o i risultati sono vecchi |
| `non citato` | nessun test lo cita |
| `dubbio` | lo metti tu: sezione 3 |

Un requisito `Must` (o senza priorità leggibile) non coperto dà `fail`; gli altri e gli `NFR` un avviso. I `Won't` e i requisiti rimossi non si contano come scoperti.

## 3. Casi dubbi

Per ogni requisito `coperto` leggi il test e i criteri di accettazione. Se il test cita il requisito ma non ne verifica il criterio, scrivi `dubbio`.

Criterio: "Dato un intervallo senza ordini, quando esporta, allora riceve un file con la sola intestazione".

```python
def test_REQ_0012_vuoto(client):          # dubbio: qualunque file va bene
    assert client.get("/ordini.csv?da=2030-01-01").status_code == 200

def test_REQ_0012_vuoto(client):          # coperto
    assert client.get("/ordini.csv?da=2030-01-01").text == "id,data,totale\n"
```

Puoi solo abbassare `coperto` a `dubbio`: ogni altra differenza dai test dà `MATRIX_INVALID`. Se un criterio su tre non è verificato, il requisito è `dubbio`.

## 4. Verdetto e requisiti scoperti

```
python "${CLAUDE_PLUGIN_ROOT}/skills/acceptance-traceability/scripts/acceptance-report.py" --root "${CLAUDE_PROJECT_DIR}" --matrix .team-memory/progetto/accettazione/matrice.md --tests tests --results <esiti1.xml> <esiti2.xml>
```

`--tests` e `--results` sono gli stessi dati a `trace-tests.py`: lo script rifà il collegamento e confronta le colonne `Test` ed `Esito`. Senza, la matrice non è verificata e l'esito è `not_run` (`RESULTS_MISSING`), mai `pass`. Se i test o gli esiti sono cambiati, rigenera la matrice. Elenco e priorità vengono dal documento dei requisiti: una riga tolta risulta scoperta. Una tabella dentro un commento HTML o un blocco di codice non conta. Per ogni voce di `gaps` proponi un task a `DevelopmentLead`, "tramite il manager":

- Giusto: "REQ-0012, intervallo senza ordini: manca il test che controlla la sola intestazione. File: `tests/test_export.py`".
- Sbagliato: "Migliorare la copertura di REQ-0012".

Al controllo di uscita di una wave guardi solo i requisiti della wave: gli altri sono scoperti perché non ancora realizzati.

## Script

| Comando | Cosa fa | Codici |
|---|---|---|
| `trace-tests.py --requirements R --tests cartella [--results F...]` | collega requisiti, test ed esiti; restituisce i conti e `matrix_md` | `REQ_NOT_COVERED`, `REQ_TEST_FAILING`, `RUN_ERROR` (errori fuori dai test, o meno risultati di quelli dichiarati dalla suite), `ID_FORMAT`, `ID_DUPLICATE`; `RESULTS_INVALID` (XML malformato o con DTD), `REQUIREMENTS_NOT_FOUND`, `PATH_NOT_FOUND`, `INPUT_*` (`fail`); `RESULTS_MISSING`, `RESULT_STALE` (risultati più vecchi dei test: rilancia), `NO_TESTS_RUN` (nessun requisito coperto), `NO_TEST_FILES`, `NO_REQUIREMENTS` (`not_run`); avvisi `ORPHAN_TEST`, `RESULT_STALE` (esiti con un ID che non corrispondono a nessun titolo), `TEST_FLAKY`, `FILE_SKIPPED` |
| `acceptance-report.py --matrix F --tests cartella --results F... [--requirements R]` | confronta la matrice con i test; verdetto e `gaps` con i criteri di accettazione | come sopra, più `MATRIX_INVALID` (tabella, riga o esito non validi, o diversi dai test) (`fail`), `ARGS_INVALID` (uno solo tra `--tests` e `--results`) (`error`); avvisi `CODE_NOT_INDICATED`, `UNDEFINED_ID` |

`not_run` vuol dire che mancano i dati: la copertura non è verificata e non è mai un successo.
