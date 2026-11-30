-- Il simulatore (30/11/2026): Mario sceglie le strategie (un report ciascuna), i micro, le prop e una finestra;
-- il Lab fa girare in background le copie identiche di book_sim, prop_sim e funded_sim (lab/giudici/) con le
-- regole delle prop del Lab, e salva il risultato. Non è un verdetto: non cambia lo stato di nessuna strategia.
-- Append-only come le run: la richiesta, chi l'ha presa, l'esito.

CREATE TABLE simulazione (
    id                   bigserial   PRIMARY KEY,
    titolo               text        NOT NULL,
    richiesta            jsonb       NOT NULL,     -- strategie (slug, report, nome), micro, prop, finestra, funded
    prop_eval_versione   integer     NOT NULL,
    prop_funded_versione integer     NOT NULL,
    autore               text        NOT NULL,
    chiesta_il           timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE simulazione_presa (
    simulazione_id bigint      NOT NULL REFERENCES simulazione (id),
    lavoratore     text        NOT NULL,
    presa_il       timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE simulazione_esito (
    simulazione_id bigint      PRIMARY KEY REFERENCES simulazione (id),
    esito          text        NOT NULL CHECK (esito IN ('fatta', 'errore')),
    risultato      jsonb,
    errore         text,
    simulatori     jsonb       NOT NULL,        -- lo sha delle copie usate
    durata_s       numeric,
    finita_il      timestamptz NOT NULL DEFAULT now()
);

CREATE TRIGGER simulazione_append_only BEFORE UPDATE OR DELETE ON simulazione
    FOR EACH ROW EXECUTE FUNCTION evento_append_only();
CREATE TRIGGER simulazione_presa_append_only BEFORE UPDATE OR DELETE ON simulazione_presa
    FOR EACH ROW EXECUTE FUNCTION evento_append_only();
CREATE TRIGGER simulazione_esito_append_only BEFORE UPDATE OR DELETE ON simulazione_esito
    FOR EACH ROW EXECUTE FUNCTION evento_append_only();
CREATE TRIGGER simulazione_niente_truncate BEFORE TRUNCATE ON simulazione
    FOR EACH STATEMENT EXECUTE FUNCTION evento_append_only();
CREATE TRIGGER simulazione_presa_niente_truncate BEFORE TRUNCATE ON simulazione_presa
    FOR EACH STATEMENT EXECUTE FUNCTION evento_append_only();
CREATE TRIGGER simulazione_esito_niente_truncate BEFORE TRUNCATE ON simulazione_esito
    FOR EACH STATEMENT EXECUTE FUNCTION evento_append_only();
