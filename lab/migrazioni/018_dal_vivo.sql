-- Il dal vivo contro il backtest (fase 3 del piano del live, 09/12/2026). Per ogni modello del book in vigore
-- (lab/modello.py) il confronto dei suoi trade con i percorsi ricampionati dell'OOS: il percentile degli ultimi N
-- trade, il drawdown dall'ultimo massimo contro le linee, il ventaglio giorno per giorno, il riquadro contro il
-- backtest e lo stato (rodaggio, buona, avviso, critica) con le soglie del perimetro.
--
-- Una riga per (giro del modello, versione del perimetro, versione del book): un perimetro con le soglie nuove o un
-- book nuovo non aspettano i dati del giorno dopo. Sola aggiunta: la storia degli stati serve anche all'avviso quando
-- una strategia scende di stato. stato è null se il perimetro non ha ancora le soglie (stati) per la destinazione.

CREATE TABLE stato_dal_vivo (
    id                 bigserial   PRIMARY KEY,
    destinazione       text        NOT NULL CHECK (destinazione IN ('prop', 'live')),
    modello_id         bigint      NOT NULL REFERENCES modello (id),
    giro_id            bigint      NOT NULL REFERENCES modello_giro (id),
    perimetro_versione integer     NOT NULL,
    book_versione      integer     NOT NULL,
    stato              text        CHECK (stato IN ('rodaggio', 'buona', 'avviso', 'critica')),
    trade              integer     NOT NULL,
    dettagli           jsonb       NOT NULL,
    creato_il          timestamptz NOT NULL DEFAULT now(),
    UNIQUE (destinazione, giro_id, perimetro_versione, book_versione)
);

CREATE TRIGGER stato_dal_vivo_append_only BEFORE UPDATE OR DELETE ON stato_dal_vivo
    FOR EACH ROW EXECUTE FUNCTION evento_append_only();
CREATE TRIGGER stato_dal_vivo_niente_truncate BEFORE TRUNCATE ON stato_dal_vivo
    FOR EACH STATEMENT EXECUTE FUNCTION evento_append_only();
