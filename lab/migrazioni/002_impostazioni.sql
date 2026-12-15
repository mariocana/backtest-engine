-- Fase 2: le impostazioni, versionate. Una versione non si modifica: si aggiunge la successiva.
--
-- Cinque tipi: perimetro (seme: lab/semi/perimetro_v1_2026-11-30.yaml, già research-engine/perimetro.yaml), pipeline_prop e pipeline_live (le soglie
-- dei giudici), prop_eval e prop_funded (multicharts/docs/prop_firms.ini e prop_funded.ini).
--
-- Ogni tipo è una catena come `evento`: `raw` è il record intero in JSON canonico, l'hash si
-- ricalcola da lì, `prev` è l'hash della versione prima. Le impostazioni NON scrivono nella
-- catena `registro`: finché /ricerca scrive ancora su trials.jsonl, il registro deve restare una
-- copia del file (PROGETTO.md, "Il registro ha due scrittori").

CREATE TABLE impostazione (
    tipo          text        NOT NULL CHECK (tipo IN ('perimetro', 'pipeline_prop', 'pipeline_live',
                                                       'prop_eval', 'prop_funded')),
    versione      integer     NOT NULL CHECK (versione >= 1),
    corpo         jsonb       NOT NULL,
    nota          text        NOT NULL CHECK (length(btrim(nota)) > 0),
    autore        text        NOT NULL,
    creata_il     timestamptz NOT NULL,
    origine       text,
    origine_testo text,
    prev          char(64)    NOT NULL,
    hash          char(64)    NOT NULL,
    raw           text        NOT NULL,
    PRIMARY KEY (tipo, versione),
    UNIQUE (tipo, hash),
    UNIQUE (tipo, prev)
);

CREATE TRIGGER impostazione_niente_modifiche
    BEFORE UPDATE OR DELETE ON impostazione
    FOR EACH ROW EXECUTE FUNCTION evento_append_only();

CREATE TRIGGER impostazione_niente_truncate
    BEFORE TRUNCATE ON impostazione
    FOR EACH STATEMENT EXECUTE FUNCTION evento_append_only();
