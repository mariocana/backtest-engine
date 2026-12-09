-- La robustezza (fase 6 del piano del live, 09/12/2026): la run `griglia`, tutti i punti degli intervalli scritti
-- nella SPEC bloccata, solo sull'IS. I risultati stanno in run_esito.metriche (in sola aggiunta come le altre run).
ALTER TABLE run DROP CONSTRAINT run_tipo_check;
ALTER TABLE run ADD CONSTRAINT run_tipo_check CHECK (tipo IN ('misura', 'meccanica', 's1', 'is', 'oos', 'griglia'));
