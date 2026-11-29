-- Fase 1: la catena degli eventi, append-only.
--
-- Ogni voce del registro (research-engine/registro/*.jsonl) diventa una riga. `raw` è la voce
-- esatta, come JSON con le chiavi in ordine: l'hash si ricalcola da lì, con la stessa regola di
-- research-engine/src/ricerca/registry.py. Le altre colonne sono una copia per le query, e
-- la verifica controlla che coincidano con `raw`.
--
-- Due catene: `registro` (le idee vere, quelle che contano nel k) e `prova` (le prove a secco
-- dell'impianto, prova_impianto.jsonl), che non contano.

CREATE TABLE evento (
    catena     text        NOT NULL CHECK (catena IN ('registro', 'prova')),
    seq        integer     NOT NULL CHECK (seq >= 0),
    ts         timestamptz NOT NULL,
    kind       text        NOT NULL,
    idea       text,
    prev       char(64)    NOT NULL,
    hash       char(64)    NOT NULL,
    raw        text        NOT NULL,
    importato  boolean     NOT NULL DEFAULT false,
    scritto_il timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (catena, seq),
    UNIQUE (catena, hash),
    UNIQUE (catena, prev)
);

CREATE INDEX evento_idea ON evento (idea);

-- Il muro: niente UPDATE, DELETE o TRUNCATE, per nessun ruolo che non disattivi i trigger.
-- La storia non si riscrive: una correzione è una voce nuova (kind 'note').
CREATE FUNCTION evento_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'evento è append-only: % vietato', TG_OP;
END
$$;

CREATE TRIGGER evento_niente_modifiche
    BEFORE UPDATE OR DELETE ON evento
    FOR EACH ROW EXECUTE FUNCTION evento_append_only();

CREATE TRIGGER evento_niente_truncate
    BEFORE TRUNCATE ON evento
    FOR EACH STATEMENT EXECUTE FUNCTION evento_append_only();
