-- La panchina del modello in avanti (14/12/2026): le strategie con il Python nel motore ma fuori dal book in vigore
-- (uccise comprese) girano anche loro sui giorni nuovi, solo per vedere che fanno. Partono dal giorno dopo la loro
-- entrata in panchina (o dall'uscita dal book) e non decidono niente: né il dal vivo né i trade reali dei conti le
-- leggono. Lo stesso slug può avere un modello del book e uno della panchina con lo stesso `dal`: il tipo è nella
-- chiave.
ALTER TABLE modello ADD COLUMN tipo text NOT NULL DEFAULT 'book' CHECK (tipo IN ('book', 'panchina'));
ALTER TABLE modello DROP CONSTRAINT modello_slug_codice_versione_dal_key;
ALTER TABLE modello ADD CONSTRAINT modello_slug_codice_versione_dal_tipo_key UNIQUE (slug, codice_versione, dal, tipo);
