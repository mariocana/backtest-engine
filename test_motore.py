"""SetStopLoss / SetProfitTarget nel motore: attivi gia' sulla barra d'ingresso, come in MultiCharts, ma solo
per gli ingressi a mercato (un ingresso a stop o limite dentro la barra li prende dalla barra dopo)."""
import datetime as dt

from dati import Barra
from motore import Motore

T0 = dt.datetime(2024, 1, 8, 9, 0)


def _barra(k, *minuti):
    """Una barra da 30 minuti fatta di minuti (o, h, l, c)."""
    sub = list(minuti)
    return Barra(T0 + dt.timedelta(minutes=30 * k), sub[0][0], max(m[1] for m in sub), min(m[2] for m in sub),
                 sub[-1][3], 1, sub)


class _Entra:
    def __init__(self, tipo, prezzo=None, stop=3.0, target=None):
        self.tipo, self.prezzo, self.stop, self.target = tipo, prezzo, stop, target
        self.p = {}

    def su_barra(self, ctx):
        if ctx.market_position == 0 and not ctx.chiusi:
            ctx.buy("L", 1, self.prezzo, self.tipo)
        ctx.set_stop_loss(self.stop)
        if self.target:
            ctx.set_profit_target(self.target)


def test_ingresso_a_mercato_stop_gia_sulla_barra_d_ingresso():
    barre = [_barra(0, (100, 100.5, 99.5, 100)),
             _barra(1, (100, 100.25, 98, 98.5), (98.5, 98.5, 96, 96.5)),      # entra a 100, lo stop a 97 scatta qui
             _barra(2, (96.5, 97, 96, 96.75))]
    tr = Motore(barre, _Entra("mercato"), esci_a_chiusura=False).gira()
    assert [(x.p_in, x.nome_out, x.p_out, x.t_out) for x in tr] == [(100, "StopLoss", 97, barre[1].t)]


def test_ingresso_a_mercato_target_gia_sulla_barra_d_ingresso():
    barre = [_barra(0, (100, 100.5, 99.5, 100)),
             _barra(1, (100, 104.5, 99.75, 104)),                            # entra a 100, il target a 104 scatta qui
             _barra(2, (104, 104.25, 103, 103.5))]
    tr = Motore(barre, _Entra("mercato", target=4.0), esci_a_chiusura=False).gira()
    assert [(x.nome_out, x.p_out, x.t_out) for x in tr] == [("ProfitTarget", 104, barre[1].t)]


def test_ingresso_a_stop_li_prende_dalla_barra_dopo():
    barre = [_barra(0, (100, 100.5, 99.5, 100)),
             _barra(1, (100, 102, 100, 101.5), (101.5, 101.5, 97, 97.5)),     # entra a 101, scende a 97: nessuno stop
             _barra(2, (97.5, 97.75, 96, 96.5))]                              # qui lo stop a 98: apre gia' sotto
    tr = Motore(barre, _Entra("stop", prezzo=101.0), esci_a_chiusura=False).gira()
    assert [(x.p_in, x.nome_out, x.p_out, x.t_out) for x in tr] == [(101, "StopLoss", 97.5, barre[2].t)]


def test_senza_set_stop_loss_niente_uscite_speciali():
    class _Solo(_Entra):
        def su_barra(self, ctx):
            if ctx.market_position == 0 and not ctx.chiusi:
                ctx.buy("L", 1)
    barre = [_barra(0, (100, 100.5, 99.5, 100)), _barra(1, (100, 100, 90, 91)), _barra(2, (91, 92, 90, 91))]
    tr = Motore(barre, _Solo("mercato"), esci_a_chiusura=False).gira()
    assert [x.nome_out for x in tr] == ["FINE"]


def test_alla_chiusura_della_barra_entra_al_suo_close_con_la_sua_ora():
    """this bar on close (15/12/2026): ingresso e uscita al close e all'ora della barra del segnale; lo stop della
    stessa chiamata vale dalla barra dopo."""
    class _Chiusura:
        p = {}

        def su_barra(self, ctx):
            if ctx.market_position == 0 and not ctx.chiusi:
                ctx.buy("L", 1, tipo="chiusura")
                ctx.sell("L-SL", ctx.b().c - 2, "stop")          # vale dalla barra dopo, con la posizione aperta
            elif ctx.market_position == 1 and ctx.i == 2:
                ctx.sell("X", tipo="chiusura")
    barre = [_barra(0, (100, 100.5, 99.5, 100.25)),                  # entra qui a 100.25, timbrato barra 0
             _barra(1, (100.25, 101, 99, 100.5)),                    # lo stop a 98.25 non scatta
             _barra(2, (100.5, 102, 100, 101.75))]                   # esce qui a 101.75, timbrato barra 2
    tr = Motore(barre, _Chiusura(), esci_a_chiusura=False).gira()
    assert [(x.t_in, x.p_in, x.nome_out, x.t_out, x.p_out) for x in tr] == \
        [(barre[0].t, 100.25, "X", barre[2].t, 101.75)]


def test_alla_chiusura_prima_del_dal_non_esegue():
    class _Sempre:
        p = {}

        def su_barra(self, ctx):
            if ctx.market_position == 0:
                ctx.buy("L", 1, tipo="chiusura")
    barre = [_barra(0, (100, 100.5, 99.5, 100)), _barra(1, (100, 101, 99, 100.5))]
    tr = Motore(barre, _Sempre(), esci_a_chiusura=False).gira(dal=barre[1].t)
    assert [(x.t_in, x.p_in) for x in tr] == [(barre[1].t, 100.5)]


def test_uptick_e_downtick_sommati_sui_minuti():
    """UpTicks / DownTicks di EasyLanguage (15/12/2026): la barra somma quelli dei suoi minuti; None se mancano."""
    from dati import aggrega
    t = dt.datetime(2024, 1, 8, 9, 1)
    m = lambda k, su, giu: (t + dt.timedelta(minutes=k), 100, 101, 99, 100, 5, su, giu)
    b = aggrega([m(0, 3, 2), m(1, 4, 1), m(2, 1, 6), m(3, 2, 2), m(4, 5, 0)], 5)
    assert [(x.su, x.giu) for x in b] == [(15, 11)]
    assert [(x.su, x.giu) for x in aggrega([(t, 100, 101, 99, 100, 5)], 5)] == [(None, None)]


def test_commissione_in_percentuale_del_controvalore():
    """comm_pct (15/12/2026, i perpetual): % del controvalore per lato, entrata e uscita, oltre al fisso."""
    from motore import Trade
    t = Trade(1, 2, T0, 10000.0, "L")
    t.t_out, t.p_out = T0, 11000.0
    assert t.dollari(1.0, 0.0) == 2000.0
    assert abs(t.dollari(1.0, 0.0, 0.05) - (2000.0 - 0.0005 * (10000 + 11000) * 2)) < 1e-9
    assert abs(t.dollari(1.0, 1.5, 0.05) - (2000.0 - 6.0 - 21.0)) < 1e-9


def test_report_scrive_la_commissione_in_percentuale(tmp_path):
    """Con comm_pct il foglio Settings dice la percentuale: il preliminare della commissione non la legge come zero."""
    import openpyxl, re, report
    from motore import Trade
    t = Trade(1, 2, T0, 10000.0, "S"); t.t_out, t.p_out, t.nome_in, t.nome_out = T0, 9900.0, "S", "X"
    st = dict(simbolo="BTCUSDT", punto=1.0, comm_lato=0.0, comm_pct=0.05)
    p = tmp_path / "r.xlsx"
    report.scrivi(str(p), [t], st, {}, "prova", "5 Minutes", T0.date(), T0.date())
    se = {r[0]: r[1] for r in openpyxl.load_workbook(p)["Settings"].iter_rows(values_only=True) if r and r[0]}
    assert se["Commission"].startswith("Percent 0.05%")
    assert not re.match(r'^\s*(0\$?|no commission)', se["Commission"], re.I)   # come check_report
