# Modello delle minacce — gestione ordini

## Diagramma dei flussi

```mermaid
flowchart LR
    subgraph internet [Internet]
        E01([E-01 Cliente])
    end
    subgraph app [Rete applicativa]
        E02[E-02 API ordini]
        E03[(E-03 Database ordini)]
    end
    E01 -->|F-01| E02
    E02 -->|F-02| E03
```

## Elementi

| ID | Elemento | Tipo | Zona di fiducia | Dati personali |
|---|---|---|---|---|
| E-01 | Cliente | entità esterna | Internet | sì |
| E-02 | API ordini | processo | Rete applicativa | sì |
| E-03 | Database ordini | archivio | Rete applicativa | sì |

## Flussi

| ID | Da | A | Contenuto | Dati personali |
|---|---|---|---|---|
| F-01 | E-01 | E-02 | Credenziali e ordini, HTTPS | sì |
| F-02 | E-02 | E-03 | Ordini, TLS | sì |

## Valutazione STRIDE

| Elemento | S | T | R | I | D | E |
|---|---|---|---|---|---|---|
| E-01 | M-01 | n/a: non eseguiamo codice sul dispositivo del cliente | M-02 | n/a: il cliente vede solo dati propri | n/a: la sua indisponibilità non tocca il sistema | n/a: nessun privilegio lato cliente |
| E-02 | n/a: identità del servizio data dal certificato TLS | n/a: immagine firmata e file system in sola lettura | M-02 | M-03 | M-04 | M-03 |
| E-03 | n/a: accetta solo l'identità dell'API | n/a: nessuna scrittura fuori dall'API | n/a: il registro degli accessi è già attivo | M-05 | n/a: raggiungibile solo dall'API, coperta da M-04 | n/a: utente senza diritti sullo schema |
| F-01 | n/a: vedi M-01 sul cliente | n/a: TLS 1.2 o superiore obbligatorio | n/a: coperto da M-02 | n/a: TLS 1.2 o superiore obbligatorio | M-04 | n/a: un flusso non ha privilegi |
| F-02 | n/a: autenticazione con certificato | n/a: TLS nella rete privata | n/a: coperto da M-02 | n/a: TLS nella rete privata | n/a: rete privata senza accesso esterno | n/a: un flusso non ha privilegi |

## Valutazione LINDDUN

| Elemento | Collegabilità | Identificabilità | Non ripudio | Rilevabilità | Divulgazione | Inconsapevolezza | Non conformità |
|---|---|---|---|---|---|---|---|
| E-01 | n/a: nessun incrocio con altre fonti | n/a: il cliente si identifica per comprare | n/a: la prova dell'ordine è voluta | M-06 | n/a: vedi M-03 | n/a: informativa mostrata alla registrazione | n/a: base giuridica nel contratto |
| E-02 | n/a: nessun incrocio con altre fonti | n/a: serve l'identità per eseguire l'ordine | n/a: la prova dell'ordine è voluta | M-06 | M-03 | n/a: informativa mostrata alla registrazione | n/a: base giuridica nel contratto |
| E-03 | n/a: nessun incrocio con altre fonti | n/a: serve l'identità per eseguire l'ordine | n/a: la prova dell'ordine è voluta | n/a: non raggiungibile dall'esterno | M-05 | n/a: informativa mostrata alla registrazione | M-07 |
| F-01 | n/a: un identificativo di sessione per accesso | n/a: serve l'identità per eseguire l'ordine | n/a: la prova dell'ordine è voluta | n/a: TLS nasconde il contenuto | n/a: TLS 1.2 o superiore obbligatorio | n/a: informativa mostrata alla registrazione | n/a: nessun trasferimento fuori dall'Unione europea |
| F-02 | n/a: rete privata | n/a: rete privata | n/a: la prova dell'ordine è voluta | n/a: rete privata | n/a: TLS nella rete privata | n/a: informativa mostrata alla registrazione | n/a: nessun trasferimento fuori dall'Unione europea |

## Minacce

| ID | Elementi | Categorie | Minaccia | P | I | Contromisura | Requisito di sicurezza | Test previsto |
|---|---|---|---|---|---|---|---|---|
| M-01 | E-01 | S | Accesso con credenziali rubate da altri siti | 4 | 4 | Secondo fattore e blocco progressivo dei tentativi | Dopo 5 tentativi falliti in 15 minuti l'accesso si blocca per 15 minuti | Prova automatica di 6 accessi falliti |
| M-02 | E-01, E-02 | R | Il cliente nega di aver confermato un ordine | 2 | 3 | Registro non modificabile delle conferme | Ogni conferma registra utente, ora e indirizzo per 12 mesi | Conferma un ordine e verifica la voce del registro |
| M-03 | E-02 | I, E, Divulgazione | Un cliente legge l'ordine di un altro cambiando l'ID | 4 | 4 | Controllo del proprietario su ogni operazione | Un ordine altrui risponde 404 | Matrice dei permessi con due clienti |
| M-04 | E-02, F-01 | D | Richieste massive rendono l'API inutilizzabile | 3 | 3 | Limite di frequenza per cliente e per indirizzo | Oltre 60 richieste al minuto la risposta è 429 | Prova di carico oltre il limite |
| M-05 | E-03 | I, Divulgazione | Una copia di riserva sottratta espone gli ordini | 2 | 5 | Copie cifrate con chiave separata | Le copie sono cifrate e la chiave non sta nello stesso account | Ripristino di prova senza la chiave: deve fallire |
| M-06 | E-01, E-02 | Rilevabilità | La registrazione rivela se un'email ha già un account | 3 | 2 | rischio accettato | - | - |
| M-07 | E-03 | Non conformità | Gli ordini restano oltre il tempo dichiarato nell'informativa | 3 | 3 | Cancellazione periodica automatica | Gli ordini si cancellano dopo 10 anni dalla chiusura | Dati scaduti di prova: spariscono alla prima esecuzione |

## Rischi accettati

| Minaccia | Motivo | Responsabile | Approvazione |
|---|---|---|---|
| M-06 | Il messaggio esplicito riduce le richieste di assistenza; il blocco di M-01 limita la raccolta | Titolare del prodotto | APR-0001 |
