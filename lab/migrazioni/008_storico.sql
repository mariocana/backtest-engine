-- Fase 8: lo storico di multicharts/docs/pipeline_status.json (le strategie di lab.py) entra nel Lab.
--
-- Una terza catena, `storico`: ogni strategia importata, la SPEC, il codice e i report hanno la loro voce, con l'ora dell'import (non si retrodata: le date e i commit di lab.py sono
-- dati nel corpo della voce `importata`). Le strategie della catena storico sono un archivio: niente
-- documenti, codice, report, run o giudizi nuovi; un nuovo tentativo è un'idea nuova con madre=.
-- I verdetti di lab.py non sono verdetti del Lab: stanno nella voce `importata`, non nella tabella verdetto.
-- Dello storico entrano solo i numeri (i report, con i trade): non i log, i README e i verbali di lab.py.

ALTER TABLE evento DROP CONSTRAINT evento_catena_check;
ALTER TABLE evento ADD CONSTRAINT evento_catena_check CHECK (catena IN ('registro', 'prova', 'storico'));

-- I report importati non sono passati dai controlli di carica_report (blocco della SPEC, finestre): lo dice
-- la colonna. L'OOS una volta sola vale per i report del Lab: lab.py ne ha girati anche due per strategia
-- (due configurazioni, un run non valido), e lo storico li tiene tutti.
ALTER TABLE report ADD COLUMN importato boolean NOT NULL DEFAULT false;
DROP INDEX report_oos_una_volta;
CREATE UNIQUE INDEX report_oos_una_volta ON report (slug, fonte) WHERE fase = 'oos' AND NOT importato;
