-- Pipeline generale (30/11/2026, decisione di Mario): la COSTRUZIONE di una strategia è una sola, senza
-- destinazione e senza criterio di edge (SPEC bloccata, s1 meccanica, IS valido, OOS valido una volta sola);
-- poi le VERIFICHE, una per destinazione: prop (passa da sola con la via A, oppure se alza il pass rate del
-- book) e live (dopo). Una verifica che non passa non manda al cimitero: le strategie le uccide Mario.

-- le impostazioni nuove: pipeline (la costruzione), verifica_prop, verifica_live. pipeline_prop e
-- pipeline_live restano per la storia (i giudizi e i report già scritti puntano lì) e non prendono versioni nuove
ALTER TABLE impostazione DROP CONSTRAINT impostazione_tipo_check;
ALTER TABLE impostazione ADD CONSTRAINT impostazione_tipo_check CHECK (tipo IN (
    'perimetro', 'pipeline_prop', 'pipeline_live', 'prop_eval', 'prop_funded',
    'pipeline', 'verifica_prop', 'verifica_live'));

-- da quale tipo di impostazione viene pipeline_versione: le righe di prima sono pipeline_prop
ALTER TABLE report ADD COLUMN pipeline_tipo text NOT NULL DEFAULT 'pipeline_prop';
ALTER TABLE giudizio ADD COLUMN pipeline_tipo text NOT NULL DEFAULT 'pipeline_prop';

-- le verifiche sono giudizi (fase prop, live); book resta per la storia
ALTER TABLE giudizio DROP CONSTRAINT giudizio_fase_check;
ALTER TABLE giudizio ADD CONSTRAINT giudizio_fase_check CHECK (fase IN ('s1', 'is', 'oos', 'book', 'prop', 'live'));

-- IS e OOS della costruzione: valido (i preliminari tornano) o invalido; il loro valido è definitivo come un passa
ALTER TABLE verdetto DROP CONSTRAINT verdetto_esito_check;
ALTER TABLE verdetto ADD CONSTRAINT verdetto_esito_check
    CHECK (esito IN ('passa', 'non passa', 'invalido', 'sospeso', 'bug', 'valido'));
DROP INDEX verdetto_finale_per_fase;
CREATE UNIQUE INDEX verdetto_finale_per_fase ON verdetto (slug, fase) WHERE esito IN ('passa', 'non passa', 'valido');

-- le run s1, is, oos prendono le finestre dalla pipeline (le run di prima da pipeline_prop)
ALTER TABLE run DROP CONSTRAINT run_impostazione_tipo_check;
ALTER TABLE run ADD CONSTRAINT run_impostazione_tipo_check
    CHECK (impostazione_tipo IN ('perimetro', 'pipeline_prop', 'pipeline'));
