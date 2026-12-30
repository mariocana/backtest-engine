# motore: backtest in Python con la semantica di MultiCharts

Serve a **scartare presto** le idee deboli: S1, IS e OOS in minuti invece che in giorni di
MultiCharts. Il report definitivo resta quello di MultiCharts, che replica la SPEC senza modifiche.

## Regole (10/11/2026)

- **Si usa su una strategia solo dopo la calibrazione**: almeno il 90% dei trade di un report MC
  ritrovati (stessa entrata, ora e lato) e net entro il 10%. Soglia scritta prima del primo confronto.
- **L'OOS in Python e' l'unico sguardo all'OOS.** Se va male, l'idea va in cimitero e non si rifa' su
  MC. Se va bene, MC lo replica: non e' un secondo sguardo.
- **Ogni idea provata qui conta nel k**, come su MC.

## Dati

In sola lettura da `datalake/` di questo repository, variabile `DATALAKE_DATA`, default
`trading-lab/datalake/data`. File `multicharts/<SIMBOLO>_1min.csv`: export di
MC da TradeStation, ora di Chicago, sessione 17-16 senza pause. Le barre da 5/15 minuti si
costruiscono da quelle a 1 minuto, che restano dentro ogni barra per il Bar Magnifier. Nessun dato
nel repo: la cache sta in `backtest-engine/.cache/` (ignorata).

**Export** con l'indicatore `backtest-engine/ExportBars.txt` (copia di quello di datalake, con le regole in
testa): storico `<SIMBOLO>_1min.csv` dal 2016, riesportato a ogni rollover, e recente
`<SIMBOLO>_recent.csv` dal workspace sempre aperto, con "From date" 2 giorni prima della fine dello
storico. Il motore li unisce e si ferma se non combaciano (rollover) o se fra i due c'e' un buco.
Simboli: @NQ, @ES (storico fino all'08/10/2026), @GC e @CL (storico da fare). Time Zone **Local**.

## Semantica (MC Classic, IOG spento, Bar Magnifier 1 minuto)

- la strategia gira alla chiusura della barra; gli ordini valgono solo per la barra dopo;
- a mercato: all'apertura della barra dopo; stop e limite cercati sulle barre da 1 minuto, con il
  percorso open → estremo piu' vicino → l'altro → close;
- nessuno stop nella barra d'ingresso (la strategia li mette alla sua chiusura), come in MC;
- `SetExitOnClose`: flat alla chiusura dell'ultima barra prima della pausa di sessione.

## Calibrazione

| strategia | report MC | trade MC | ritrovati | stesse uscite | net MC → motore | esito |
|---|---|---|---|---|---|---|
| DPB | `DPB_S5_OOS_2025-2026` (fino al 07/10/2026) | 1.421 | **100%** | 1.418 | $84.220 → $85.010 (+0,9%) | ✅ |
| DPB | `DPB_S2_IS_mode0` (2020-2024) | 3.499 | **100%** | 3.499 | $194.110 → $195.440 (+0,7%) | ✅ |
| OBO | `OBO_S2_IS_2020-2024` | 455 | **100%** | **455** | $182.680 → $182.680 (0,0%) | ✅ |
| OBO | `OBO_S5_OOS_2025-2026` (fino al 07/10/2026) | 160 | **100%** | 156 | $63.185 → $63.220 (+0,1%) | ✅ |
| GAR (`pct1`) | `GAR_S4_IS_A_pct1` (IS 2020-2024) | 1.255 | **98,8%** | 1.232 | $86.555 → $83.865 (−3,1%) | ✅ |
| GAR (`pct1`) | `GAR_S5_OOS_A_pct1_2025-2026` (fino al 02/11/2026) | 353 | **98,6%** | 347 | $166.505 → $168.785 (+1,4%) | ✅ |

**GAR: i report MC dell'oro sono in ora di New York.** Il template era 24/7 con Time Zone Exchange, che su COMEX e' ET: `RangeStart 2000` era 20:00 ET (19:00 Chicago) e `ExitTime 1000` 10:00 ET (09:00 Chicago). Con l'orologio di Chicago il motore ritrovava il 9% dei trade; con i dati spostati di +1 ora (`ore=1` nel registro) il 99%. Su un grafico a Time Zone Local (Chicago) gli stessi input sono `RangeStart 1900`, `RangeEnd 2300`, `ExitTime 900`: con 2000/0/1000 si gira un'altra strategia.

OBO verifica cose che DPB non usa: ADX di Wilder, ATR giornaliero, EMA, ordini d'uscita messi
insieme all'ingresso (attivi gia' nella barra del fill, `OBO-L-SL0`) e l'arrotondamento al tick di
stop e target, nel verso prudente. Gli scarti OOS di OBO: due entrate dell'11/09/2026, dati riscritti.

Gli scarti di DPB: 3 trade OOS con l'entrata a 0,25-0,50 punti (dati di TradeStation riscritti dopo il
report) e un giorno, il 18/07/2024, che nel report MC non c'e' (4 trade in piu' nel motore).

```bash
python3 backtest-engine/calibra.py dpb multicharts/strategies/DriftPullback/reports/DPB_S2_IS_mode0.xlsx --diff
python3 backtest-engine/calibra.py obo multicharts/strategies/OvernightBiasORB/reports/OBO_S2_IS_2020-2024.xlsx --diff
python3 backtest-engine/calibra.py gar multicharts/strategies/GoldAsianRange/reports/GAR_S4_IS_A_pct1.xlsx --set=MaxRangePct=1 --diff
```

## Nella pipeline (era `lab.py`: tolto il 30/11/2026, ora giudica il Lab)

```bash
python3 backtest-engine/esegui.py obo s1  multicharts/strategies/OvernightBiasORB/SPEC.md     # + report _x10
python3 backtest-engine/esegui.py obo is  multicharts/strategies/OvernightBiasORB/SPEC.md
python3 backtest-engine/esegui.py obo oos multicharts/strategies/OvernightBiasORB/SPEC.md
python3 backtest-engine/lab/cliente.py --ruolo mario giudica <slug> <fase> <report_id>  # il verdetto, nel Lab
```

- Il report del motore ha la forma di quello di MC: `check_report`, i controlli dello Stage 1,
  `gate_marginale` e `book_sim` lo leggono uguale (provato su OBO: stesse misure del report MC).
- La riga `Fonte` di Settings finisce nel verdetto (`fonte: motore`).
- Il suffisso `_motore` e' un rerun per il k, non una variante.
- `replica`: soglia della calibrazione (90% dei trade, net entro il 10%). Scrive
  `verdicts/<SPEC>_<fase>_replica.md` e una riga nel log della strategia.
- Finestre: s1 = ultimi 100 giorni di dati; is = 2020-2024; oos = 2025 → ultimo giorno completo.

## Struttura

| file | cosa |
|---|---|
| `dati.py` | CSV da 1 minuto → barre con le barre da 1 minuto dentro; in cache solo i minuti dello storico, per anno, con un tetto (`DATI_CACHE_MAX_GB`, default 10) |
| `motore.py` | ordini, fill, trade (P&L in punti, escursioni), contesto con i nomi di EasyLanguage |
| `strategie/` | una strategia per file, registrata in `strategie/__init__.py` |
| `mc_report.py` | List of Trades di un report MC |
| `calibra.py` | motore contro report MC |
| `esegui.py` | una fase della pipeline: report nella cartella della strategia |
| `report.py` | il report .xlsx con la forma di quello di MC |
