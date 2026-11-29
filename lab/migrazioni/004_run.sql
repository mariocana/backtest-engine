-- Fase 4: le run del motore.
--
-- 1. Il codice Python si può legare anche a un'ipotesi: la misura preliminare di /ricerca gira sulla
--    "Regola eseguibile" dell'ipotesi, prima che esista una SPEC. S1 e IS restano solo su codice
--    legato a una SPEC bloccata (lo controlla lab/run.py).
ALTER TABLE codice DROP CONSTRAINT codice_doc_tipo_check;
ALTER TABLE codice ALTER COLUMN doc_tipo DROP DEFAULT;
ALTER TABLE codice RENAME COLUMN spec_versione TO doc_versione;
ALTER TABLE codice ADD CONSTRAINT codice_doc_tipo_check CHECK (doc_tipo IN ('spec', 'ipotesi'));
ALTER TABLE codice ADD CONSTRAINT codice_ipotesi_solo_python CHECK (doc_tipo = 'spec' OR linguaggio = 'python');

-- 2. Una run è tre righe, mai modificate: la richiesta, la presa in carico del lavoratore, l'esito.
--    Lo stato si legge da quali righe esistono (in coda, in corso, fatta, errore).
CREATE TABLE run (
    id                    bigserial   PRIMARY KEY,
    slug                  text        NOT NULL REFERENCES strategia (slug),
    tipo                  text        NOT NULL CHECK (tipo IN ('misura', 's1', 'is')),
    linguaggio            text        NOT NULL DEFAULT 'python' CHECK (linguaggio = 'python'),
    codice_versione       integer     NOT NULL,
    parametri             jsonb       NOT NULL,
    impostazione_tipo     text        NOT NULL CHECK (impostazione_tipo IN ('perimetro', 'pipeline_prop')),
    impostazione_versione integer     NOT NULL,
    autore                text        NOT NULL,
    chiesta_il            timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (slug, linguaggio, codice_versione) REFERENCES codice (slug, linguaggio, versione),
    FOREIGN KEY (impostazione_tipo, impostazione_versione) REFERENCES impostazione (tipo, versione)
);

CREATE TABLE run_presa (
    run_id     bigint      PRIMARY KEY REFERENCES run (id),
    lavoratore text        NOT NULL,
    presa_il   timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE run_esito (
    run_id        bigint      PRIMARY KEY REFERENCES run (id),
    esito         text        NOT NULL CHECK (esito IN ('fatta', 'errore')),
    dal           date,
    al            date,
    motore_commit text,
    dati          jsonb,                         -- impronta dei CSV: nome, dimensione, sha256
    parametri     jsonb,                         -- quelli usati davvero: DEFAULT più le modifiche
    metriche      jsonb,
    report_ids    bigint[]    NOT NULL DEFAULT '{}',
    errore        text,
    durata_s      numeric,
    finita_il     timestamptz NOT NULL DEFAULT now()
);

CREATE TRIGGER run_append_only BEFORE UPDATE OR DELETE ON run
    FOR EACH ROW EXECUTE FUNCTION evento_append_only();
CREATE TRIGGER run_presa_append_only BEFORE UPDATE OR DELETE ON run_presa
    FOR EACH ROW EXECUTE FUNCTION evento_append_only();
CREATE TRIGGER run_esito_append_only BEFORE UPDATE OR DELETE ON run_esito
    FOR EACH ROW EXECUTE FUNCTION evento_append_only();
CREATE TRIGGER run_niente_truncate BEFORE TRUNCATE ON run
    FOR EACH STATEMENT EXECUTE FUNCTION evento_append_only();
CREATE TRIGGER run_presa_niente_truncate BEFORE TRUNCATE ON run_presa
    FOR EACH STATEMENT EXECUTE FUNCTION evento_append_only();
CREATE TRIGGER run_esito_niente_truncate BEFORE TRUNCATE ON run_esito
    FOR EACH STATEMENT EXECUTE FUNCTION evento_append_only();
