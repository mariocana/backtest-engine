-- Fase 8: lo storico di multicharts/docs/pipeline_status.json (le strategie di lab.py) entra nel Lab.
--
-- Una terza catena, `storico`: ogni strategia importata, i suoi documenti, il codice, i report e gli
-- allegati hanno la loro voce, con l'ora dell'import (non si retrodata: le date e i commit di lab.py sono
-- dati nel corpo della voce `importata`). Le strategie della catena storico sono un archivio: niente
-- documenti, codice, report, run o giudizi nuovi; un nuovo tentativo è un'idea nuova con madre=.
-- I verdetti di lab.py non sono verdetti del Lab: stanno nella voce `importata`, non nella tabella verdetto.

ALTER TABLE evento DROP CONSTRAINT evento_catena_check;
ALTER TABLE evento ADD CONSTRAINT evento_catena_check CHECK (catena IN ('registro', 'prova', 'storico'));

-- `storico`: la voce di pipeline_status.json (famiglia, strumento, stadi, note, metriche, log), come testo
ALTER TABLE documento DROP CONSTRAINT documento_tipo_check;
ALTER TABLE documento ADD CONSTRAINT documento_tipo_check
    CHECK (tipo IN ('ipotesi', 'critica', 'spec', 'dossier', 'nota', 'storico'));

-- I report importati non sono passati dai controlli di carica_report (blocco della SPEC, finestre): lo dice
-- la colonna. L'OOS una volta sola vale per i report del Lab: lab.py ne ha girati anche due per strategia
-- (due configurazioni, un run non valido), e lo storico li tiene tutti.
ALTER TABLE report ADD COLUMN importato boolean NOT NULL DEFAULT false;
DROP INDEX report_oos_una_volta;
CREATE UNIQUE INDEX report_oos_una_volta ON report (slug, fonte) WHERE fase = 'oos' AND NOT importato;

-- Tutto il resto della cartella: log, csv, .MCReport, run non validi, README, verbali di lab.py, studi.
CREATE TABLE allegato (
    id          bigserial   PRIMARY KEY,
    slug        text        NOT NULL REFERENCES strategia (slug),
    nome_file   text        NOT NULL,
    percorso    text        NOT NULL,              -- relativo a trading-lab, come era nel repo
    dati        bytea       NOT NULL,
    sha256      char(64)    NOT NULL,
    motivo      text        NOT NULL,              -- perché è un allegato e non un report o un documento
    autore      text        NOT NULL,
    caricato_il timestamptz NOT NULL DEFAULT now(),
    UNIQUE (slug, sha256, nome_file)
);
CREATE TRIGGER allegato_append_only BEFORE UPDATE OR DELETE ON allegato
    FOR EACH ROW EXECUTE FUNCTION evento_append_only();
CREATE TRIGGER allegato_niente_truncate BEFORE TRUNCATE ON allegato
    FOR EACH STATEMENT EXECUTE FUNCTION evento_append_only();
