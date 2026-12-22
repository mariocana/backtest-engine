"""Un report .xlsx con la forma di quello di MultiCharts, da una lista di trade del motore.

Stessi fogli e colonne che leggono i giudici del Lab (check_report.py, gate_marginale.py, book_sim.py): la
pipeline non distingue un report del motore da uno di MC, se non per la riga `Fonte` di Settings.
P&L come MC: contratti NQ full-size, valore del punto e commissione per lato nel P&L di ogni trade.
"""
import datetime as dt, subprocess, os
import openpyxl

FONTE = 'motore Python (backtest-engine/)'


def _sha():
    try:
        return subprocess.run(['git', 'rev-parse', '--short', 'HEAD'], capture_output=True, text=True,
                              cwd=os.path.dirname(os.path.abspath(__file__))).stdout.strip()
    except OSError:
        return '?'


def scrivi(path, trades, st, inp, nome_strategia, compressione, dal, al, slippage_tick=None):
    """slippage_tick (il Lab, 22/12/2026): tick di slippage per lato da togliere a ogni trade; il report scrive quanti
    ne ha dentro. None (esegui.py): nessuno slippage."""
    punto, comm = st['punto'], st['comm_lato']
    tick = st.get('tick', 0.25)
    slip = lambda t: 2 * (slippage_tick or 0) * tick * punto * t.qta_eq
    netto = lambda t: t.dollari(punto, comm, st.get('comm_pct', 0.0)) - slip(t)
    wb = openpyxl.Workbook()
    wb.active.title = 'Strategy Analysis'
    wb.active.append(['Strategy Performance Summary'])
    wb.active.append([])
    net = sum(netto(t) for t in trades)
    wb.active.append(['', 'All Trades'])
    wb.active.append(['Net Profit', net])
    wb.active.append(['Total # of Trades', len(trades)])

    lt = wb.create_sheet('List of Trades')
    lt.append(['List of Trades'])
    lt.append([])
    lt.append(['Trade #', 'Order #', 'Type', 'Signal', 'Date', 'Time', 'Price', 'Contracts', 'Profit ($)',
               'Profit (%)', 'Cum. Profit ($)', 'Cum. Profit (%)', 'Run-up ($)', 'Run-up (%)',
               'Drawdown ($)', 'Drawdown (%)'])
    cum = 0.0
    for n, t in enumerate(trades, 1):
        pl = netto(t)
        cum += pl
        lato = 'Long' if t.lato > 0 else 'Short'
        q = t.qta_eq      # = t.qta senza gambe in calo; con le gambe parziali la quantita' che paga gli stessi costi
        lt.append([n, 2 * n - 1, 'Entry' + lato, t.nome_in, t.t_in, t.t_in, t.p_in, q, pl, None, cum,
                   None, t.su * punto * q - comm * q - slip(t) / 2, None,
                   t.giu * punto * q - comm * q - slip(t) / 2, None])
        lt.append([None, 2 * n, 'Exit' + lato, t.nome_out, t.t_out, t.t_out, t.p_out, q])

    se = wb.create_sheet('Settings')
    se.append(['Settings'])
    se.append([])
    se.append([nome_strategia])
    for k, v in inp.items():
        se.append([k, str(v)])
    cts = sorted({t.qta_eq for t in trades})
    gambe = bool(getattr(st.get('classe'), 'gambe_parziali', False))
    variabile = gambe or bool(getattr(st.get('classe'), 'taglia_variabile', False))
    se.append(['Fonte', '%s, commit %s' % (FONTE, _sha())])
    se.append(['Finestra', '%s -> %s' % (dal, al)])
    se.append(['Symbol Name', '@' + st['simbolo']])
    pct = st.get('comm_pct', 0.0)
    if pct:     # i perpetual (15/12/2026): % del controvalore per lato, come "% of Trade Value" di MultiCharts
        se.append(['Commission', 'Percent %g%% of Trade Value per side' % pct
                   + (' + %g$ per Contract' % comm if comm else '')])
    else:
        se.append(['Commission', '%g$ per Contract [Fixed %g$ per Contract]' % (comm, comm)])
    se.append(['Backtesting Assumptions', 'Fill Limit price or better (Classic mode)'])
    if slippage_tick is None:
        se.append(['Slippage', '0$ per Trade'])
    else:
        se.append(['Slippage', '%g ticks' % slippage_tick])
        se.append(['Slippage nel profitto', '%g ticks per lato' % slippage_tick])
    se.append(['Compression', compressione])
    se.append(['Bar Magnifier', 'Enabled1 Minute'])
    se.append(['Point Value', '$%g' % punto])
    if trades:
        se.append(['Start Date', trades[0].t_in])
        # come MC: Start Date = primo trade, End Date = ultima barra del grafico (Globex: 16:00)
        se.append(['End Date', dt.datetime.combine(al, dt.time(16, 0))])
    se.append(['Backtesting Mode', 'Classic'])
    if variabile:     # la quantita' (frazionaria) la decide la strategia a ogni ingresso: lo dicono giudici e slippage
        se.append(['Taglia', 'variabile'])
        se.append(['Contratti', 'variabile (%d valori, da %g a %g)' % (len(cts), cts[0], cts[-1]) if cts else 'variabile'])
    else:
        se.append(['Contratti', ', '.join(map(str, cts))])
    if gambe:     # ribilanciamento: Contracts = volume eseguito / 2; le gambe sono nel foglio Fills
        se.append(['Gambe', 'parziali (%d eseguiti in piu\' dell\'ingresso e dell\'uscita; Contracts = meta\' del volume '
                            'eseguito, per commissione e slippage su ogni eseguito)' % sum(len(t.fills) - 1 for t in trades)])
    se.append(['Export Time', dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)])
    if gambe:         # un foglio a parte, che i giudici non leggono: Trade #, eseguiti con segno (+ cresce, - cala)
        fl = wb.create_sheet('Fills')
        fl.append(['Trade #', 'Date', 'Time', 'Signal', 'Price', 'Contracts'])
        for n, t in enumerate(trades, 1):
            for f in t.fills:
                fl.append([n, f[0], f[0], f[3], f[1], f[2]])
            fl.append([n, t.t_out, t.t_out, t.nome_out, t.p_out, -t.qta])
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    wb.save(path)
    return net
