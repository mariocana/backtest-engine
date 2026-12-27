-- Il ritardo di una barra (ritardo.py): la run `ritardo`, l'IS rigirato con gli ingressi una barra dopo. Solo IS,
-- informativa; i risultati stanno in run_esito.metriche come le altre run.
ALTER TABLE run DROP CONSTRAINT run_tipo_check;
ALTER TABLE run ADD CONSTRAINT run_tipo_check CHECK (tipo IN ('misura', 'meccanica', 's1', 'is', 'oos', 'griglia', 'ritardo'));
