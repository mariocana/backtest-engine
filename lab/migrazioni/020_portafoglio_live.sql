-- Il portafoglio live (fase 7 del piano del live, 09/12/2026): il conto personale e le versioni che ci girano, come
-- impostazione versionata (come il book), con lo stesso blocco morbido.
ALTER TABLE impostazione DROP CONSTRAINT impostazione_tipo_check;
ALTER TABLE impostazione ADD CONSTRAINT impostazione_tipo_check CHECK (tipo IN (
    'perimetro', 'pipeline_prop', 'pipeline_live', 'prop_eval', 'prop_funded',
    'pipeline', 'verifica_prop', 'verifica_live', 'book', 'portafoglio_live'));
