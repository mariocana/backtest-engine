-- I due cancelli prima delle run (lab/cancelli.py): la deroga al troncamento «non verificabile» e la revisione
-- critica prima dell'OOS. Solo tabelle nuove: niente di quello che c'è cambia.

-- La deroga sta sulla run di meccanica che l'ha resa necessaria: la versione di codice e i parametri sono i suoi.
CREATE TABLE deroga_troncamento (
    id              bigserial   PRIMARY KEY,
    slug            text        NOT NULL REFERENCES strategia (slug),
    run_id          bigint      NOT NULL UNIQUE REFERENCES run (id),
    codice_versione integer     NOT NULL,
    motivo          text        NOT NULL CHECK (btrim(motivo) <> ''),
    autore          text        NOT NULL,
    creata_il       timestamptz NOT NULL DEFAULT now()
);

-- La revisione critica: cosa ha letto (codice python, EasyLanguage, SPEC), quanti errori dimostrati restano aperti,
-- quante obiezioni, il testo. Una revisione nuova è una riga nuova: per lo stesso codice conta l'ultima.
CREATE TABLE revisione (
    id              bigserial   PRIMARY KEY,
    slug            text        NOT NULL REFERENCES strategia (slug),
    codice_versione integer,                       -- python; null solo per una strategia senza python
    el_versione     integer,                       -- EasyLanguage letto; null se non è stato letto
    spec_versione   integer     NOT NULL,
    errori_aperti   integer     NOT NULL CHECK (errori_aperti >= 0),
    obiezioni       integer     NOT NULL CHECK (obiezioni >= 0),
    testo           text        NOT NULL CHECK (btrim(testo) <> ''),
    sha256          char(64)    NOT NULL,
    autore          text        NOT NULL,
    creata_il       timestamptz NOT NULL DEFAULT now(),
    CHECK (codice_versione IS NOT NULL OR el_versione IS NOT NULL)
);

CREATE INDEX revisione_slug ON revisione (slug);

CREATE TRIGGER deroga_troncamento_append_only BEFORE UPDATE OR DELETE ON deroga_troncamento
    FOR EACH ROW EXECUTE FUNCTION evento_append_only();
CREATE TRIGGER deroga_troncamento_niente_truncate BEFORE TRUNCATE ON deroga_troncamento
    FOR EACH STATEMENT EXECUTE FUNCTION evento_append_only();
CREATE TRIGGER revisione_append_only BEFORE UPDATE OR DELETE ON revisione
    FOR EACH ROW EXECUTE FUNCTION evento_append_only();
CREATE TRIGGER revisione_niente_truncate BEFORE TRUNCATE ON revisione
    FOR EACH STATEMENT EXECUTE FUNCTION evento_append_only();
