-- Il diario della sentinella arriva dal bridge su Railway (05/12/2026, PIANO-LIVE fase 0a), non più da una cartella
-- Syncthing. `seq` è il numero della riga sul bridge: il Lab chiede le righe dopo la più alta che ha. Le righe
-- importate dalla cartella (prima del bridge) non ce l'hanno.
ALTER TABLE sentinella_riga ADD COLUMN seq bigint;
CREATE INDEX sentinella_seq ON sentinella_riga (seq);
