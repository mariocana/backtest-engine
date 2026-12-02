-- Le destinazioni (02/12/2026, decisione di Mario): una strategia finisce all'OOS; dove gira lo decidono i tab
-- Prop e Live, con uno stato per versione calcolato da qui (esclusa, attiva, pronta, non entra, da riprovare, da
-- provare). Tutto append-only.

-- La prova d'ingresso: la versione contro il book in vigore (prop) o il portafoglio (live), con le soglie della
-- verifica della destinazione. Una per versione e per versione del book: se il book cambia si riprova. Le prove
-- `storico` vengono da lab.py (gate marginale, prop sim) e non hanno un book del Lab.
CREATE TABLE ingresso (
    id                 bigserial   PRIMARY KEY,
    destinazione       text        NOT NULL CHECK (destinazione IN ('prop', 'live')),
    slug               text        NOT NULL REFERENCES strategia (slug),
    book_versione      integer,                  -- la versione del book contro cui si è provata (NULL: storico)
    storico            boolean     NOT NULL DEFAULT false,
    esito              text        NOT NULL CHECK (esito IN ('passa', 'non passa')),
    via                text,                     -- prop: A (da sola) o book (alza il pass rate del book)
    micro              numeric,
    opzioni            jsonb       NOT NULL DEFAULT '{}',
    metriche           jsonb       NOT NULL DEFAULT '{}',
    avvisi             jsonb       NOT NULL DEFAULT '[]',
    output             text        NOT NULL DEFAULT '',
    verifica_versione  integer,                  -- verifica_prop (o verifica_live) usata
    prop_eval_versione integer,
    giudici            jsonb,
    simulazioni_prima  integer     NOT NULL DEFAULT 0,   -- quante simulazioni avevano già incluso la versione
    nota               text,
    autore             text        NOT NULL,
    creata_il          timestamptz NOT NULL DEFAULT now(),
    CHECK (storico OR book_versione IS NOT NULL)
);
CREATE UNIQUE INDEX ingresso_una_volta ON ingresso (destinazione, slug, book_versione) WHERE NOT storico;

-- "Per questa destinazione no": vale l'ultima riga (attiva false la riammette)
CREATE TABLE esclusione (
    destinazione text        NOT NULL CHECK (destinazione IN ('prop', 'live')),
    slug         text        NOT NULL REFERENCES strategia (slug),
    n            integer     NOT NULL CHECK (n >= 1),
    attiva       boolean     NOT NULL,
    nota         text        NOT NULL CHECK (length(btrim(nota)) > 0),
    autore       text        NOT NULL,
    creata_il    timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (destinazione, slug, n)
);

CREATE TRIGGER ingresso_append_only BEFORE UPDATE OR DELETE ON ingresso
    FOR EACH ROW EXECUTE FUNCTION evento_append_only();
CREATE TRIGGER ingresso_niente_truncate BEFORE TRUNCATE ON ingresso
    FOR EACH STATEMENT EXECUTE FUNCTION evento_append_only();
CREATE TRIGGER esclusione_append_only BEFORE UPDATE OR DELETE ON esclusione
    FOR EACH ROW EXECUTE FUNCTION evento_append_only();
CREATE TRIGGER esclusione_niente_truncate BEFORE TRUNCATE ON esclusione
    FOR EACH STATEMENT EXECUTE FUNCTION evento_append_only();
