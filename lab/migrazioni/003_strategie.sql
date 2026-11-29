-- Fase 3: strategie, documenti, codice e report. Tutto append-only: una correzione è una versione nuova.
--
-- La nascita, il blocco della SPEC, i caricamenti e le uccisioni sono anche voci della catena
-- `evento` (stessa transazione), così ognuno ha un'ora che non si può riscrivere. Il blocco della
-- SPEC prende il posto del commit git (`registrata: <sha>` in lab.py).

CREATE TABLE strategia (
    slug               text        PRIMARY KEY CHECK (slug ~ '^[a-z][a-z0-9_]*$'),
    catena             text        NOT NULL,
    titolo             text        NOT NULL,
    porta              text        CHECK (porta IN ('user', 'researcher')),
    orizzonte          text,
    mercato            text,
    destinazione       text,
    madre              text        REFERENCES strategia (slug),
    perimetro_versione integer,                    -- NULL per le idee importate dal file
    nata_il            timestamptz NOT NULL,
    evento_seq         integer     NOT NULL,
    FOREIGN KEY (catena, evento_seq) REFERENCES evento (catena, seq)
);

CREATE TABLE documento (
    slug      text        NOT NULL REFERENCES strategia (slug),
    tipo      text        NOT NULL CHECK (tipo IN ('ipotesi', 'critica', 'spec', 'dossier', 'nota')),
    versione  integer     NOT NULL CHECK (versione >= 1),
    testo     text        NOT NULL,
    sha256    char(64)    NOT NULL,
    autore    text        NOT NULL,
    creato_il timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (slug, tipo, versione)
);

CREATE TABLE codice (
    slug          text        NOT NULL REFERENCES strategia (slug),
    linguaggio    text        NOT NULL CHECK (linguaggio IN ('easylanguage', 'python')),
    versione      integer     NOT NULL CHECK (versione >= 1),
    nome_file     text        NOT NULL,
    testo         text        NOT NULL,
    sha256        char(64)    NOT NULL,
    doc_tipo      text        NOT NULL DEFAULT 'spec' CHECK (doc_tipo = 'spec'),
    spec_versione integer     NOT NULL,
    motore        jsonb,                           -- solo python: classe, simbolo, tf, punto, costi
    autore        text        NOT NULL,
    creato_il     timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (slug, linguaggio, versione),
    FOREIGN KEY (slug, doc_tipo, spec_versione) REFERENCES documento (slug, tipo, versione),
    CHECK ((linguaggio = 'python') = (motore IS NOT NULL))
);

CREATE TABLE report (
    id            bigserial   PRIMARY KEY,
    slug          text        NOT NULL REFERENCES strategia (slug),
    fase          text        NOT NULL CHECK (fase IN ('s1', 'is', 'oos', 'book')),
    fonte         text        NOT NULL CHECK (fonte IN ('mc', 'motore')),
    doc_tipo      text        NOT NULL DEFAULT 'spec' CHECK (doc_tipo = 'spec'),
    spec_versione integer     NOT NULL,
    pipeline_versione integer NOT NULL,            -- le finestre di pipeline_prop usate per la fase
    nome_file     text        NOT NULL,
    xlsx          bytea       NOT NULL,
    sha256        char(64)    NOT NULL,
    export_time   timestamp   NOT NULL,            -- ora del PC che ha esportato: fuso ignoto
    settings      jsonb       NOT NULL,
    n_trade       integer     NOT NULL,
    netto         numeric     NOT NULL,
    autore        text        NOT NULL,
    caricato_il   timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (slug, doc_tipo, spec_versione) REFERENCES documento (slug, tipo, versione),
    UNIQUE (slug, sha256)
);

-- L'OOS si gira una volta sola: un report OOS per strategia e per fonte (il motore, poi MC che lo replica).
CREATE UNIQUE INDEX report_oos_una_volta ON report (slug, fonte) WHERE fase = 'oos';

CREATE TABLE trade (
    report_id   bigint    NOT NULL REFERENCES report (id),
    n           integer   NOT NULL,
    lato        smallint  NOT NULL CHECK (lato IN (-1, 1)),
    qta         integer   NOT NULL,
    t_in        timestamp NOT NULL,
    p_in        numeric   NOT NULL,
    segnale_in  text,
    t_out       timestamp,
    p_out       numeric,
    segnale_out text,
    profitto    numeric   NOT NULL,
    run_up      numeric,
    drawdown    numeric,
    PRIMARY KEY (report_id, n)
);

CREATE TRIGGER strategia_append_only BEFORE UPDATE OR DELETE ON strategia
    FOR EACH ROW EXECUTE FUNCTION evento_append_only();
CREATE TRIGGER documento_append_only BEFORE UPDATE OR DELETE ON documento
    FOR EACH ROW EXECUTE FUNCTION evento_append_only();
CREATE TRIGGER codice_append_only BEFORE UPDATE OR DELETE ON codice
    FOR EACH ROW EXECUTE FUNCTION evento_append_only();
CREATE TRIGGER report_append_only BEFORE UPDATE OR DELETE ON report
    FOR EACH ROW EXECUTE FUNCTION evento_append_only();
CREATE TRIGGER trade_append_only BEFORE UPDATE OR DELETE ON trade
    FOR EACH ROW EXECUTE FUNCTION evento_append_only();
CREATE TRIGGER strategia_niente_truncate BEFORE TRUNCATE ON strategia
    FOR EACH STATEMENT EXECUTE FUNCTION evento_append_only();
CREATE TRIGGER documento_niente_truncate BEFORE TRUNCATE ON documento
    FOR EACH STATEMENT EXECUTE FUNCTION evento_append_only();
CREATE TRIGGER codice_niente_truncate BEFORE TRUNCATE ON codice
    FOR EACH STATEMENT EXECUTE FUNCTION evento_append_only();
CREATE TRIGGER report_niente_truncate BEFORE TRUNCATE ON report
    FOR EACH STATEMENT EXECUTE FUNCTION evento_append_only();
CREATE TRIGGER trade_niente_truncate BEFORE TRUNCATE ON trade
    FOR EACH STATEMENT EXECUTE FUNCTION evento_append_only();
