-- Fase 7: la run "meccanica", come backtest-engine/meccanica.py: solo conteggi, giorni e orari sull'in-sample,
-- per chi scrive la strategia (gli agenti). Non conta nel tetto mensile: non dice se la regola guadagna.
ALTER TABLE run DROP CONSTRAINT run_tipo_check;
ALTER TABLE run ADD CONSTRAINT run_tipo_check CHECK (tipo IN ('misura', 'meccanica', 's1', 'is', 'oos'));
