# Modello del dominio — gestione ordini

Un solo contesto: ordini e clienti cambiano insieme e li segue lo stesso gruppo (REQ-0001).

## Entità

| Entità | Termine | Aggregato | Descrizione |
|---|---|---|---|
| CLIENTE | Cliente | Cliente | Chi compra; resta lo stesso se cambia nome o indirizzo |
| ORDINE | Ordine | Ordine | Richiesta di acquisto con un suo ciclo di vita |
| RIGA_ORDINE | Riga d'ordine | Ordine | Prodotto e quantità; non esiste senza il suo ordine |

## Oggetti valore

| Oggetto valore | Termine | Usato da | Descrizione |
|---|---|---|---|
| Importo | Importo | ORDINE, RIGA_ORDINE | Centesimi interi più valuta; due importi uguali sono lo stesso importo |

## Aggregati

| Aggregato | Radice | Perché è un confine |
|---|---|---|
| Cliente | CLIENTE | I dati del cliente cambiano senza toccare i suoi ordini |
| Ordine | ORDINE | Il totale deve coincidere con le righe a ogni salvataggio |

## Invarianti

| ID | Invariante | Aggregato | Requisiti | Dove si garantisce |
|---|---|---|---|---|
| INV-01 | Il totale dell'ordine è la somma delle righe | Ordine | REQ-0002 | Radice dell'aggregato, nella stessa transazione |
| INV-02 | La quantità di una riga è maggiore di zero | Ordine | REQ-0002 | Vincolo CHECK nello schema |
| INV-03 | L'email identifica un solo cliente | Cliente | REQ-0001 | Vincolo UNIQUE nello schema |

## Diagramma ER

```mermaid
erDiagram
    CLIENTE ||--o{ ORDINE : "effettua"
    ORDINE ||--|{ RIGA_ORDINE : "contiene"
    CLIENTE {
        uuid id PK
        text email UK
        text nome
    }
    ORDINE {
        uuid id PK
        uuid cliente_id FK
        text stato "bozza, confermato, annullato"
        bigint totale_centesimi
        char(3) valuta
        timestamptz creato_il
    }
    RIGA_ORDINE {
        uuid ordine_id PK, FK
        int numero PK
        text prodotto
        int quantita
        bigint prezzo_centesimi
    }
```

## Note

- "Prodotto" resta un testo: nessun requisito ne chiede il catalogo.
