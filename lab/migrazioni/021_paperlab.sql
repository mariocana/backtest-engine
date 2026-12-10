-- Il Paperlab (fase 8 del piano del live, 10/12/2026): genomi fatti di pezzi delle strategie con il Python nel motore,
-- in paper solo sui giorni dopo la loro nascita, un test sequenziale per dire quando uno è buono e una generazione al
-- giorno. Non promuove niente: un genoma buono si propone, e l'idea che ne nasce riparte da s1 con il numero di
-- genomi provati nel k della famiglia.
--
-- - paperlab_genoma: un genoma, una volta sola (id = impronta dei geni, anche fra i ritirati).
-- - paperlab_generazione: chi nasce e chi si ritira a ogni generazione.
-- - paperlab_giro / paperlab_risultato: ogni ricalcolo di un mercato, con i trade di ogni genoma (per 1 contratto,
--   crudi) e le metriche per micro con i costi.
-- - paperlab_segno: pin, unpin, ritiri a mano e proposte, di Mario.
-- Tutto in sola aggiunta. La catena `paperlab` tiene generazioni e proposte, senza P&L.

ALTER TABLE evento DROP CONSTRAINT evento_catena_check;
ALTER TABLE evento ADD CONSTRAINT evento_catena_check CHECK (catena IN ('registro', 'prova', 'storico', 'conti', 'paperlab'));

CREATE TABLE paperlab_genoma (
    id          text        PRIMARY KEY,
    nome        text        NOT NULL,
    mercato     text        NOT NULL,
    tf          integer     NOT NULL,
    geni        jsonb       NOT NULL,
    generazione integer     NOT NULL,
    nato_il     date        NOT NULL,                  -- il primo giorno in paper: i giorni prima sono riscaldamento
    genitori    jsonb       NOT NULL DEFAULT '[]',
    origine     text        NOT NULL CHECK (origine IN ('seme', 'incrocio', 'nuovo')),
    creato_il   timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE paperlab_generazione (
    n          integer     PRIMARY KEY,
    per_giorno date        NOT NULL,                   -- l'ultimo giorno completo dei dati quando è nata
    nati       jsonb       NOT NULL,
    ritirati   jsonb       NOT NULL,
    autore     text        NOT NULL,
    creata_il  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE paperlab_giro (
    id            bigserial   PRIMARY KEY,
    mercato       text        NOT NULL,
    al            date,
    impronta      jsonb,
    commit_motore text        NOT NULL,
    esito         text        NOT NULL CHECK (esito IN ('ok', 'errore')),
    errore        text,
    creato_il     timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX paperlab_giro_ultimo ON paperlab_giro (mercato, id DESC);

CREATE TABLE paperlab_risultato (
    giro_id   bigint NOT NULL REFERENCES paperlab_giro (id),
    genoma_id text   NOT NULL REFERENCES paperlab_genoma (id),
    trade     jsonb  NOT NULL,
    aperti    jsonb  NOT NULL,
    metriche  jsonb  NOT NULL,
    stato     text   NOT NULL CHECK (stato IN ('SEED', 'WATCH', 'CANDIDATE', 'RETIRED')),
    PRIMARY KEY (giro_id, genoma_id)
);
CREATE INDEX paperlab_risultato_genoma ON paperlab_risultato (genoma_id, giro_id DESC);

CREATE TABLE paperlab_segno (
    id         bigserial   PRIMARY KEY,
    genoma_id  text        NOT NULL REFERENCES paperlab_genoma (id),
    tipo       text        NOT NULL CHECK (tipo IN ('pin', 'unpin', 'ritiro', 'proposta')),
    nota       text,
    dati       jsonb       NOT NULL DEFAULT '{}',
    autore     text        NOT NULL,
    creato_il  timestamptz NOT NULL DEFAULT now()
);

CREATE TRIGGER paperlab_genoma_append_only BEFORE UPDATE OR DELETE ON paperlab_genoma
    FOR EACH ROW EXECUTE FUNCTION evento_append_only();
CREATE TRIGGER paperlab_generazione_append_only BEFORE UPDATE OR DELETE ON paperlab_generazione
    FOR EACH ROW EXECUTE FUNCTION evento_append_only();
CREATE TRIGGER paperlab_giro_append_only BEFORE UPDATE OR DELETE ON paperlab_giro
    FOR EACH ROW EXECUTE FUNCTION evento_append_only();
CREATE TRIGGER paperlab_risultato_append_only BEFORE UPDATE OR DELETE ON paperlab_risultato
    FOR EACH ROW EXECUTE FUNCTION evento_append_only();
CREATE TRIGGER paperlab_segno_append_only BEFORE UPDATE OR DELETE ON paperlab_segno
    FOR EACH ROW EXECUTE FUNCTION evento_append_only();
CREATE TRIGGER paperlab_genoma_niente_truncate BEFORE TRUNCATE ON paperlab_genoma
    FOR EACH STATEMENT EXECUTE FUNCTION evento_append_only();
CREATE TRIGGER paperlab_generazione_niente_truncate BEFORE TRUNCATE ON paperlab_generazione
    FOR EACH STATEMENT EXECUTE FUNCTION evento_append_only();
CREATE TRIGGER paperlab_giro_niente_truncate BEFORE TRUNCATE ON paperlab_giro
    FOR EACH STATEMENT EXECUTE FUNCTION evento_append_only();
CREATE TRIGGER paperlab_risultato_niente_truncate BEFORE TRUNCATE ON paperlab_risultato
    FOR EACH STATEMENT EXECUTE FUNCTION evento_append_only();
CREATE TRIGGER paperlab_segno_niente_truncate BEFORE TRUNCATE ON paperlab_segno
    FOR EACH STATEMENT EXECUTE FUNCTION evento_append_only();
