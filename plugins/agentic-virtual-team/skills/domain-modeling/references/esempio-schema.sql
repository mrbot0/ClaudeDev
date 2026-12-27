-- Schema v1 — gestione ordini. Dal modello in progetto/dominio/modello.md.
CREATE TABLE cliente (
    id    uuid PRIMARY KEY,
    email text NOT NULL UNIQUE,                               -- INV-03
    nome  text NOT NULL
);

CREATE TABLE ordine (
    id               uuid PRIMARY KEY,
    cliente_id       uuid NOT NULL REFERENCES cliente (id),
    stato            text NOT NULL CHECK (stato IN ('bozza', 'confermato', 'annullato')),
    totale_centesimi bigint NOT NULL CHECK (totale_centesimi >= 0),
    valuta           char(3) NOT NULL,
    creato_il        timestamptz NOT NULL
);

CREATE TABLE riga_ordine (
    ordine_id        uuid NOT NULL REFERENCES ordine (id) ON DELETE CASCADE,
    numero           int NOT NULL,
    prodotto         text NOT NULL,
    quantita         int NOT NULL CHECK (quantita > 0),       -- INV-02
    prezzo_centesimi bigint NOT NULL CHECK (prezzo_centesimi >= 0),
    PRIMARY KEY (ordine_id, numero)
);

CREATE INDEX ordine_cliente_idx ON ordine (cliente_id);
