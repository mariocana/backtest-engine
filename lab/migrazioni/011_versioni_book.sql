-- Strategie e versioni (01/12/2026, decisione di Mario): una STRATEGIA è il codice e l'idea (VaultBreak, Gold
-- Asian Range); le sue VERSIONI sono le righe di `strategia` della stessa famiglia (la radice della catena di
-- `madre` e le sue varianti): ognuna con la sua SPEC, il suo grafico e i suoi input, i suoi report, verdetti e
-- stato. Le regole (SPEC bloccata, OOS una volta, un verdetto per fase, LIVE) restano sulla versione.
--
-- Gli input si leggono dai report (MultiCharts li scrive nei settings); il nome della versione, la sessione e
-- il fuso del grafico non ci sono: li scrive Mario qui. Append-only: vale l'ultima riga della versione.

CREATE TABLE scheda_versione (
    slug      text        NOT NULL REFERENCES strategia (slug),
    n         integer     NOT NULL CHECK (n >= 1),
    nome      text        CHECK (nome IS NULL OR length(btrim(nome)) > 0),
    sessione  text,
    fuso      text,
    nota      text,
    autore    text        NOT NULL,
    creata_il timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (slug, n)
);
CREATE TRIGGER scheda_versione_append_only BEFORE UPDATE OR DELETE ON scheda_versione
    FOR EACH ROW EXECUTE FUNCTION evento_append_only();
CREATE TRIGGER scheda_versione_niente_truncate BEFORE TRUNCATE ON scheda_versione
    FOR EACH STATEMENT EXECUTE FUNCTION evento_append_only();

-- Il book di una prop come impostazione versionata: la prop, le versioni che ci girano e i micro di ciascuna
ALTER TABLE impostazione DROP CONSTRAINT impostazione_tipo_check;
ALTER TABLE impostazione ADD CONSTRAINT impostazione_tipo_check CHECK (tipo IN (
    'perimetro', 'pipeline_prop', 'pipeline_live', 'prop_eval', 'prop_funded',
    'pipeline', 'verifica_prop', 'verifica_live', 'book'));
