-- Fase 5b: il book (gate marginale), l'OOS dal motore, la replica in MultiCharts.

-- il giudizio del book usa anche le regole delle prop (prop_firms.ini generato da prop_eval)
ALTER TABLE giudizio ADD COLUMN prop_eval_versione integer;

-- l'OOS si gira anche col motore, dal passo di pipeline (lab/run.py: dopo l'IS passato, una volta sola)
ALTER TABLE run DROP CONSTRAINT run_tipo_check;
ALTER TABLE run ADD CONSTRAINT run_tipo_check CHECK (tipo IN ('misura', 's1', 'is', 'oos'));

-- lab.py replica: il report MC che replica una fase giudicata sul report del motore
CREATE TABLE replica (
    id             bigserial   PRIMARY KEY,
    giudizio_id    bigint      NOT NULL REFERENCES giudizio (id),
    slug           text        NOT NULL REFERENCES strategia (slug),
    fase           text        NOT NULL,
    report_mc_id   bigint      NOT NULL REFERENCES report (id),
    esito          text        NOT NULL CHECK (esito IN ('ok', 'non ok')),
    trade_mc       integer     NOT NULL,
    trade_motore   integer     NOT NULL,
    in_comune      integer     NOT NULL,
    quota          numeric     NOT NULL,
    scarto         numeric,
    testo          text        NOT NULL,
    autore         text        NOT NULL,
    creata_il      timestamptz NOT NULL DEFAULT now()
);
CREATE TRIGGER replica_append_only BEFORE UPDATE OR DELETE ON replica
    FOR EACH ROW EXECUTE FUNCTION evento_append_only();
CREATE TRIGGER replica_niente_truncate BEFORE TRUNCATE ON replica
    FOR EACH STATEMENT EXECUTE FUNCTION evento_append_only();
