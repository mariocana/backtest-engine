-- Fin dove il Lab ha preso il diario dal bridge, per archivio (05/12/2026). L'archivio è il nome che il bridge dà
-- al suo database: se il volume su Railway si perde, il diario riparte da seq 1 con un nome nuovo, e il Lab riparte
-- da capo invece di aspettare righe dopo un seq che non arriverà più. Il cursore va avanti anche sulle righe che il
-- Lab aveva già ((file, riga) uguali): così non le riscarica a ogni giro. È uno stato di lavoro, non uno storico:
-- si aggiorna.
CREATE TABLE sentinella_cursore (
    archivio   text PRIMARY KEY,
    seq        bigint NOT NULL,
    aggiornato timestamptz NOT NULL DEFAULT now()
);
