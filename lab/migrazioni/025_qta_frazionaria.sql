-- Quantita' frazionaria (18/12/2026): le strategie a taglia variabile (BTC, taglia decisa dalla strategia a ogni
-- ingresso) hanno trade da 0,05 contratti. Con integer il report del motore finiva troncato a 0 e riletto come 1.
-- Gli interi di prima restano gli stessi valori (1 -> 1).
ALTER TABLE trade ALTER COLUMN qta TYPE double precision;
ALTER TABLE modello_trade ALTER COLUMN qta TYPE double precision;
