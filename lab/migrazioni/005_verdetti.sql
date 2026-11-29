-- Fase 5a: giudizi e verdetti, come `lab.py giudica` e `lab.py verbale`.
--
-- Un giudizio è il calcolo: il report, la SPEC, le opzioni, le versioni delle impostazioni, lo sha delle
-- copie dei giudici, e quello che ne esce (esito dello script, metriche, preliminari, avvisi, testo).
-- Un verdetto è la decisione su un giudizio: l'esito dello script, oppure invalido / sospeso (con una
-- nota), bug per lo s1. Tutto append-only.

CREATE TABLE giudizio (
    id                bigserial   PRIMARY KEY,
    slug              text        NOT NULL REFERENCES strategia (slug),
    fase              text        NOT NULL CHECK (fase IN ('s1', 'is', 'oos', 'book')),
    report_id         bigint      NOT NULL REFERENCES report (id),
    report_x10_id     bigint      REFERENCES report (id),
    spec_versione     integer     NOT NULL,
    pipeline_versione integer     NOT NULL,
    opzioni           jsonb       NOT NULL,
    via               text,
    k                 integer,
    soglia_t          numeric,
    esito_script      text,
    metriche          jsonb       NOT NULL,
    prelim            jsonb       NOT NULL,
    avvisi            jsonb       NOT NULL,
    output            text        NOT NULL,
    giudici           jsonb       NOT NULL,
    autore            text        NOT NULL,
    creato_il         timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE verdetto (
    id          bigserial   PRIMARY KEY,
    giudizio_id bigint      NOT NULL REFERENCES giudizio (id),
    slug        text        NOT NULL REFERENCES strategia (slug),
    fase        text        NOT NULL,
    esito       text        NOT NULL CHECK (esito IN ('passa', 'non passa', 'invalido', 'sospeso', 'bug')),
    nota        text,
    autore      text        NOT NULL,
    creato_il   timestamptz NOT NULL DEFAULT now()
);

-- un giudizio ha al più una decisione finale (sospeso si può ripetere);
-- una fase di una strategia ha al più un passa / non passa (invalido e bug lasciano rigiudicare)
CREATE UNIQUE INDEX verdetto_finale_per_giudizio ON verdetto (giudizio_id) WHERE esito <> 'sospeso';
CREATE UNIQUE INDEX verdetto_finale_per_fase ON verdetto (slug, fase) WHERE esito IN ('passa', 'non passa');

CREATE TRIGGER giudizio_append_only BEFORE UPDATE OR DELETE ON giudizio
    FOR EACH ROW EXECUTE FUNCTION evento_append_only();
CREATE TRIGGER verdetto_append_only BEFORE UPDATE OR DELETE ON verdetto
    FOR EACH ROW EXECUTE FUNCTION evento_append_only();
CREATE TRIGGER giudizio_niente_truncate BEFORE TRUNCATE ON giudizio
    FOR EACH STATEMENT EXECUTE FUNCTION evento_append_only();
CREATE TRIGGER verdetto_niente_truncate BEFORE TRUNCATE ON verdetto
    FOR EACH STATEMENT EXECUTE FUNCTION evento_append_only();
