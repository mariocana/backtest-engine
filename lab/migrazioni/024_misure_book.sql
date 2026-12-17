-- Le misure di una strategia contro il book di una prop (17/12/2026, fase 2 del book per prop): via A e gate
-- marginale nella pagina della strategia, solo informativi. Ogni misura è una riga; il contatore "quante volte l'ho
-- misurata contro questo book" è il conto delle righe per (slug, prop, versione del book). Niente stati, niente
-- prove d'ingresso: nessuno legge questa tabella per decidere.
CREATE TABLE misura_book (
    id            bigserial   PRIMARY KEY,
    slug          text        NOT NULL REFERENCES strategia (slug),
    prop          text        NOT NULL CHECK (prop <> ''),
    book_versione integer     NOT NULL,
    inversa       boolean     NOT NULL DEFAULT false,    -- la strategia era già nel book: book senza vs book con
    micro         numeric     NOT NULL,
    esito         text        NOT NULL CHECK (esito IN ('passa', 'non passa')),
    risultato     jsonb       NOT NULL DEFAULT '{}',
    autore        text        NOT NULL,
    creata_il     timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX misura_book_chiave ON misura_book (slug, prop, book_versione);
