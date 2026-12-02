-- I conti (02/12/2026, decisione di Mario: tutto nel Lab, niente file in giro). Prendono il posto di
-- multicharts/live/conti.csv e delle sue cartelle. Un conto è prop (un'eval, poi il funded) o live; ogni
-- cambiamento (apertura, numeri, chiusura) è una versione nuova del suo corpo, l'ultima vale. I file (dashboard,
-- ordini, log, report del grafico, note) stanno nel DB. Tutto append-only; ogni scrittura è anche una voce della
-- catena `conti`, come le strategie nella loro.

ALTER TABLE evento DROP CONSTRAINT evento_catena_check;
ALTER TABLE evento ADD CONSTRAINT evento_catena_check CHECK (catena IN ('registro', 'prova', 'storico', 'conti'));

CREATE TABLE conto (
    id           text        PRIMARY KEY CHECK (id ~ '^[a-z0-9][a-z0-9_-]*$'),
    destinazione text        NOT NULL CHECK (destinazione IN ('prop', 'live')),
    autore       text        NOT NULL,
    creato_il    timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE conto_versione (
    conto     text        NOT NULL REFERENCES conto (id),
    n         integer     NOT NULL CHECK (n >= 1),
    corpo     jsonb       NOT NULL,
    nota      text        NOT NULL CHECK (length(btrim(nota)) > 0),
    autore    text        NOT NULL,
    creata_il timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (conto, n)
);

CREATE TABLE conto_file (
    id          bigserial   PRIMARY KEY,
    conto       text        NOT NULL REFERENCES conto (id),
    nome        text        NOT NULL,
    tipo        text        NOT NULL,          -- dashboard, ordini, log, report, note, altro
    sha256      char(64)    NOT NULL,
    dati        bytea       NOT NULL,
    autore      text        NOT NULL,
    caricato_il timestamptz NOT NULL DEFAULT now(),
    UNIQUE (conto, sha256)
);

CREATE TRIGGER conto_append_only BEFORE UPDATE OR DELETE ON conto
    FOR EACH ROW EXECUTE FUNCTION evento_append_only();
CREATE TRIGGER conto_niente_truncate BEFORE TRUNCATE ON conto
    FOR EACH STATEMENT EXECUTE FUNCTION evento_append_only();
CREATE TRIGGER conto_versione_append_only BEFORE UPDATE OR DELETE ON conto_versione
    FOR EACH ROW EXECUTE FUNCTION evento_append_only();
CREATE TRIGGER conto_versione_niente_truncate BEFORE TRUNCATE ON conto_versione
    FOR EACH STATEMENT EXECUTE FUNCTION evento_append_only();
CREATE TRIGGER conto_file_append_only BEFORE UPDATE OR DELETE ON conto_file
    FOR EACH ROW EXECUTE FUNCTION evento_append_only();
CREATE TRIGGER conto_file_niente_truncate BEFORE TRUNCATE ON conto_file
    FOR EACH STATEMENT EXECUTE FUNCTION evento_append_only();
