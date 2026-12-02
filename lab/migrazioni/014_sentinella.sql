-- La sentinella dei conti (live_sentinel, 02/12/2026): il Lab importa qui il diario che la sentinella scrive sul VPS
-- (foto dei conti, avvisi, battiti) e che Syncthing porta sul Mac. Una riga del diario, una riga qui: si sa sempre
-- da quale file e da quale riga viene. Append-only.

CREATE TABLE sentinella_riga (
    file        text        NOT NULL,          -- relativo alla cartella del diario: AAAA-MM-GG/diario_...jsonl
    riga        integer     NOT NULL CHECK (riga >= 1),
    tipo        text        NOT NULL,          -- avvio, regole, foto, avviso, battito, telegram
    ts          timestamptz NOT NULL,
    account     text,
    conto       text,                          -- l'id del conto nel Lab (dalla sentinella, che lo sa da regole.json)
    dati        jsonb       NOT NULL,
    importata_il timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (file, riga)
);
CREATE INDEX sentinella_conto ON sentinella_riga (conto, tipo, ts DESC);
CREATE INDEX sentinella_tipo ON sentinella_riga (tipo, ts DESC);

CREATE TRIGGER sentinella_append_only BEFORE UPDATE OR DELETE ON sentinella_riga
    FOR EACH ROW EXECUTE FUNCTION evento_append_only();
CREATE TRIGGER sentinella_niente_truncate BEFORE TRUNCATE ON sentinella_riga
    FOR EACH STATEMENT EXECUTE FUNCTION evento_append_only();
