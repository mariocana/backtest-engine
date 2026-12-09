-- Il modello in avanti (fase 1 del piano del live, 09/12/2026). Ogni giorno il motore rifà girare ogni strategia
-- del book sui dati nuovi, dal giorno in cui è entrata nel book: i suoi trade sono "il modello" contro cui si
-- confrontano i conti (fasi 2 e 3).
--
-- - modello: una strategia, una versione del suo python, un ingresso nel book. Se esce e rientra, o se arriva un
--   python nuovo, è un modello nuovo. `replica` dice se il python ha una replica di MultiCharts registrata.
-- - modello_giro: ogni ricalcolo, quando cambiano i dati (o il book). Si rifà tutto da `dal`: i contratti continui
--   aggiustati cambiano i prezzi del passato a ogni rollover, ma non i punti. Se un trade già chiuso cambia ora,
--   lato o punti, l'esito è "cambiato" e la lista dice quali: il passato del modello non cambia senza che si veda.
-- - modello_trade: i trade chiusi del giro, crudi (prezzi e punti, 1 contratto, senza costi né slippage: li
--   mettono le fasi che confrontano, con il perimetro). La posizione ancora aperta sta in modello_giro.aperti.
-- Tutto in sola aggiunta, come le simulazioni.

CREATE TABLE modello (
    id              bigserial   PRIMARY KEY,
    slug            text        NOT NULL REFERENCES strategia (slug),
    codice_versione integer     NOT NULL,
    dal             date        NOT NULL,
    motore          jsonb       NOT NULL,
    replica         jsonb       NOT NULL,
    creato_il       timestamptz NOT NULL DEFAULT now(),
    UNIQUE (slug, codice_versione, dal)
);

CREATE TABLE modello_giro (
    id            bigserial   PRIMARY KEY,
    modello_id    bigint      NOT NULL REFERENCES modello (id),
    fino          date,                                  -- il book da cui è uscita: il modello si ferma il giorno prima
    al            date,                                  -- l'ultimo giorno calcolato
    impronta      jsonb,                                 -- i file di dati usati (nome, sha256, ETag)
    commit_motore text        NOT NULL,
    esito         text        NOT NULL CHECK (esito IN ('ok', 'cambiato', 'errore')),
    errore        text,
    trade         integer     NOT NULL DEFAULT 0,
    punti         numeric     NOT NULL DEFAULT 0,
    aperti        jsonb       NOT NULL DEFAULT '[]',
    cambiati      jsonb       NOT NULL DEFAULT '[]',
    creato_il     timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX modello_giro_ultimo ON modello_giro (modello_id, id DESC);

CREATE TABLE modello_trade (
    giro_id  bigint    NOT NULL REFERENCES modello_giro (id),
    n        integer   NOT NULL,
    lato     smallint  NOT NULL CHECK (lato IN (-1, 1)),
    qta      integer   NOT NULL,
    t_in     timestamp NOT NULL,
    p_in     numeric   NOT NULL,
    t_out    timestamp NOT NULL,
    p_out    numeric   NOT NULL,
    nome_out text,
    punti    numeric   NOT NULL,
    PRIMARY KEY (giro_id, n)
);

CREATE TRIGGER modello_append_only BEFORE UPDATE OR DELETE ON modello
    FOR EACH ROW EXECUTE FUNCTION evento_append_only();
CREATE TRIGGER modello_giro_append_only BEFORE UPDATE OR DELETE ON modello_giro
    FOR EACH ROW EXECUTE FUNCTION evento_append_only();
CREATE TRIGGER modello_trade_append_only BEFORE UPDATE OR DELETE ON modello_trade
    FOR EACH ROW EXECUTE FUNCTION evento_append_only();
CREATE TRIGGER modello_niente_truncate BEFORE TRUNCATE ON modello
    FOR EACH STATEMENT EXECUTE FUNCTION evento_append_only();
CREATE TRIGGER modello_giro_niente_truncate BEFORE TRUNCATE ON modello_giro
    FOR EACH STATEMENT EXECUTE FUNCTION evento_append_only();
CREATE TRIGGER modello_trade_niente_truncate BEFORE TRUNCATE ON modello_trade
    FOR EACH STATEMENT EXECUTE FUNCTION evento_append_only();
