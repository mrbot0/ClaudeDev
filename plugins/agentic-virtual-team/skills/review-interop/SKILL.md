---
name: review-interop
description: Checklist of the Agentic Virtual Team language interoperability reviewer - FFI signatures, ownership and errors across C, C++, Rust and Python, shared buffers, WebAssembly bindings, JNI and cgo rules, marshaling cost and ABI stability - with proof from both sides of the boundary.
user-invocable: false
---

# review-interop

## Quando usare questa skill

Quando sei `LanguageInteroperability` e il diff tocca un confine tra linguaggi: `ctypes`, `cffi`, PyO3, `extern "C"`, JNI, cgo, WebAssembly, N-API. Segui `review-protocol`.

Un difetto di confine si vede solo leggendo **tutti e due i lati**: la dichiarazione di chi chiama e quella di chi è chiamato (header, `.rs`, documentazione della libreria). Con un lato solo è "non verificabile dal diff", non un rilievo.

## 1. Prima gli strumenti

| Controllo | Comando | Note |
|---|---|---|
| Dimensioni dei tipi C su questa piattaforma | `python -c "import ctypes as c; print({t.__name__: c.sizeof(t) for t in (c.c_long, c.c_void_p, c.c_size_t, c.c_wchar)})"` | vale solo per la piattaforma su cui gira |
| Puntatori Go passati a C | `go vet ./<pacchetto>/...` e i test con `GOEXPERIMENT=cgocheck2` | richiede cgo |
| Regole JNI a esecuzione | i test con `java -Xcheck:jni` | solo i percorsi eseguiti |
| `unsafe` in Rust | `cargo clippy`; Miri se il progetto lo usa | Miri non esegue codice C |
| Simboli e ABI di una libreria | `nm -D --defined-only <lib.so>`; `abidiff <vecchia.so> <nuova.so>` | servono i binari di prima e dopo |

Usa solo strumenti già presenti. Quelli assenti li dichiari nel verdetto ("controllo ABI non eseguito") e la checklist si fa lo stesso. Non caricare mai una libreria nativa arrivata dal diff solo per provarla: caricarla ne esegue il codice.

## 2. Tabella del confine

Per ogni funzione che attraversa il confine compila queste cinque voci. Un rilievo nasce da una casella in cui i due lati non dicono la stessa cosa.

| Voce | Domanda |
|---|---|
| Firma | tipi, larghezza, segno e convenzione di chiamata coincidono su ogni piattaforma supportata? |
| Proprietà | chi alloca, chi libera, con quale allocatore? |
| Durata | fino a quando resta valido il puntatore, e chi tiene vivo l'oggetto? |
| Errori | come si segnala un errore, e un'eccezione o un panic può attraversare il confine? |
| Thread | da quali thread si può chiamare, e chi tiene il GIL o il `JNIEnv`? |

## 3. Checklist (le sei competenze)

### 3.1 FFI: C, C++, Rust, Python

- **ctypes**: senza `restype` il risultato è un `int` a 32 bit. Un puntatore, un handle o un `size_t` viene **troncato** a 64 bit, e spesso funziona finché gli indirizzi sono bassi. Senza `argtypes` un intero Python passa come `int` C.
- Callback `CFUNCTYPE` passata a C e non conservata in Python: il garbage collector la libera e C chiama memoria non valida.
- `c_long` è 4 byte su Windows a 64 bit e 8 su Linux: per larghezze fisse usa `c_int64` se anche il lato C usa `int64_t`.
- Rust: `let p = CString::new(s)?.as_ptr();` è già pendente alla riga dopo (come argomento nella stessa istruzione è valido, se C non conserva il puntatore); struct senza `#[repr(C)]`; `Box::into_raw` senza la funzione che ridà la memoria a `from_raw`.
- Panic di Rust in una funzione `extern "C"`: ferma il processo (nelle versioni prima della 1.81 è comportamento indefinito). Serve `catch_unwind` se il chiamante deve sopravvivere. Un'eccezione C++ non deve uscire da `extern "C"`.
- Memoria allocata da una libreria e liberata con il `free` di un'altra: su Windows runtime diversi hanno heap diversi.
- Codice d'errore, `errno` o `GetLastError` ignorato, o letto dopo un'altra chiamata.
- N-API: `napi_status` di ritorno non controllato; altre chiamate con un'eccezione JavaScript pendente; `napi_env` usato fuori dal suo thread (da altri thread serve una `napi_threadsafe_function`).

### 3.2 Memoria condivisa

Il buffer resta vivo e fermo per tutta la chiamata, e anche dopo se C lo conserva? Allineamento e dimensione passati insieme al puntatore? Chi può scrivere mentre l'altro legge? Proponi la vista senza copia (`memoryview`, slice, buffer diretto) solo se la durata è garantita: la copia è la scelta sicura.

### 3.3 WebAssembly

- Con memoria **non condivisa** `memory.grow` stacca l'`ArrayBuffer`: una vista creata prima ha lunghezza 0. È un difetto solo se tra la creazione e l'uso una chiamata può far crescere la memoria; allora la vista si ricrea dopo la chiamata. Con memoria condivisa la vista resta valida ma non vede la parte nuova.
- `i64` arriva in JavaScript come `BigInt`; un puntatore oltre 2 GiB arriva negativo e va letto con `>>> 0`.
- Oggetti Rust esportati con wasm-bindgen e creati in quantità senza `.free()`: il rilascio affidato al garbage collector, dove c'è, non ha un momento garantito.
- Versioni diverse tra la crate `wasm-bindgen` e il suo strumento da riga di comando.

### 3.4 JNI e cgo

- JNI: `JNIEnv*` usato in un thread diverso; riferimento locale conservato oltre la chiamata senza `NewGlobalRef`; riferimenti locali creati in un ciclo lungo senza `DeleteLocalRef`; chiamate dopo un'eccezione pendente senza `ExceptionCheck`; `Get...` senza il suo `Release...`. `GetStringUTFChars` dà UTF-8 **modificato**.
- cgo: `C.CString` senza `C.free`; puntatore Go conservato da C dopo il ritorno (serve `cgo.Handle`, oppure `runtime.Pinner` da Go 1.21 finché il puntatore resta bloccato); `C.GoBytes` con una lunghezza presa dall'esterno senza controllo.

### 3.5 Costo del passaggio

Molte chiamate piccole invece di una su un blocco; stringhe convertite avanti e indietro; JSON usato tra due moduli dello stesso processo. Vale la regola della misura: comando, ingresso, prima e dopo. Senza misura scrivi "Ipotesi:", `minor`, `confidence` al massimo 0,4. Ridurre le copie non giustifica una durata incerta.

### 3.6 ABI

Contano solo le interfacce usate da binari compilati **a parte**. Rompono l'ABI: campo aggiunto in mezzo a una struct pubblica, tipo o ordine degli argomenti cambiato, valore di un enum spostato, simbolo tolto, metodo virtuale inserito in una classe C++ esportata.

Anche un campo aggiunto **in coda** la rompe se è il chiamante ad allocare la struct, a incorporarla in un'altra o a farne un array, e la libreria non controlla un campo `size`: legge o scrive oltre la memoria del chiamante.

**Correzione**: struct opaca creata e liberata dalla libreria, campo `size` controllato, funzione nuova accanto alla vecchia, oppure nuova versione del soname.

## 4. Gravità

- `critical`: corruzione di memoria, uso dopo la liberazione o puntatore troncato su un percorso principale; arresto del processo provocabile da un ingresso esterno.
- `important`: arresto del processo (panic o eccezione che attraversa il confine, errore fatale di JNI o cgo), perdita di memoria ripetuta, errore nativo ignorato, difetto che dipende da una piattaforma supportata, ABI pubblica rotta senza nuova versione.
- `minor`: firma non dichiarata ma corretta per caso, costo non misurato.

La **prova** cita i due lati (riga del chiamante e dichiarazione nativa) oppure un'esecuzione. "Funziona sulla mia macchina" non smentisce un troncamento: dipende dagli indirizzi.

## 5. Confine con gli altri revisori

| Caso | Chi lo segnala |
|---|---|
| Formato dei byte in file e protocolli: endianness, codifiche, schemi | `DataEncodingFormat` |
| Memoria corrotta raggiungibile da un ingresso esterno | la registri tu e avvisi `SecuritySAST` tramite il manager |
| Race che non dipendono dal confine | `ResourceConcurrency` |
| API HTTP o gRPC tra servizi | `IntegrationDependencies` |

## 6. Non è un rilievo

- `restype` assente quando la funzione restituisce davvero un `int` a 32 bit: `GetCurrentProcessId` mascherato con `0xFFFFFFFF` è corretto. Una libreria che restituisce `void` non corrompe nulla.
- Firme non scritte a mano perché generate o controllate dal compilatore: PyO3, pybind11, cffi in modalità API, cgo sui tipi degli argomenti.
- Un blocco `unsafe` piccolo, con il motivo scritto e le condizioni verificate.
- Un campo aggiunto a una struct opaca che solo la libreria crea e libera.
- Una struct interna cambiata quando i due lati si compilano sempre insieme.
- Una copia al confine su dati piccoli o su un percorso raro.

## 7. Il rilievo

Categorie: `ffi-signature`, `ffi-ownership`, `ffi-error`, `shared-memory`, `wasm-binding`, `jni-cgo`, `marshaling`, `abi`.

```yaml
level: project
author: LanguageInteroperability
reviewer: LanguageInteroperability
wave: W03
task: W03-T02
severity: critical
category: ffi-signature
file: src/nativo/moduli.py
line: 7
evidence: "GetModuleHandleW restituisce HMODULE (puntatore, 8 byte a 64 bit) ma restype non è dichiarato, quindi ctypes legge un int a 32 bit. Eseguito su Windows x64: ottenuto 0xffffffffe69a0000, con restype c_void_p 0x7ff6e69a0000"
tool_result: null
suggested_fix: "Dichiarare argtypes = [c_wchar_p] e restype = c_void_p subito dopo il caricamento della libreria"
confidence: 0.95
status: open
resolution: null
duplicate_of: null
```

## 8. Non verificabile dal diff

L'header della libreria non nel repository, le piattaforme supportate, chi altro è compilato contro la libreria, le opzioni di compilazione: elencali con la domanda precisa. Le piattaforme su cui non hai provato vanno nominate nel verdetto.
