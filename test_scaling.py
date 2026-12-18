"""Scaling-in "0-1-1" sullo stesso lato (18/12/2026): due SELL LIMIT (Short1 = 100, Short2 = 101), uscite sull'intera
posizione (TP 90, SL 105, uscita a tempo a mercato), un solo ciclo al giorno. La strategia qui e' un modello
compatto di reversal_europa_asia_es; il motore e' quello vero.

    .venv/bin/python -m pytest test_scaling.py
"""
import datetime as dt

from dati import Barra
from misura import misura
from motore import Motore, Trade

T0 = dt.datetime(2024, 1, 8, 9, 0)
S1, S2, TP, SL = 100.0, 101.0, 90.0, 105.0
PUNTO, COMM = 50.0, 2.0


def barra(k, *minuti):
    """Una barra da 30 minuti (k-esima dalle 09:00) fatta di minuti (o, h, l, c)."""
    sub = list(minuti)
    return Barra(T0 + dt.timedelta(minutes=30 * k), sub[0][0], max(m[1] for m in sub), min(m[2] for m in sub),
                 sub[-1][3], 1, sub)


def piatta(k, px=95.0):
    return barra(k, (px, px + 0.25, px - 0.25, px))


class Rev:
    """Solo Short, 0-1-1: Short1 e Short2 a limite, TP e SL sull'intera posizione, un ciclo al giorno,
    uscita a tempo a mercato all'apertura della barra `flat_k`."""
    p = {}
    max_contratti_lato = 2

    def __init__(self, flat_k=None):
        self.flat_k, self.giorno, self.n0 = flat_k, None, 0

    def su_barra(self, ctx):
        g = ctx.b().t.date()
        if g != self.giorno:
            self.giorno, self.n0 = g, ctx.total_trades
        if ctx.contratti == 0 and ctx.total_trades > self.n0:
            return                                              # ciclo di oggi gia' chiuso
        if ctx.contratti and ctx.i + 1 == self.flat_k:
            ctx.buy_to_cover('Flat')                            # a mercato, all'apertura della barra dopo
            return
        if ctx.contratti == 0:
            ctx.sell_short('S1', 1, S1, 'limite')
        if ctx.contratti < 2:
            ctx.sell_short('S2', 1, S2, 'limite')
        ctx.buy_to_cover('SL', SL, 'stop')
        ctx.buy_to_cover('TP', TP, 'limite')


class RevUno(Rev):
    max_contratti_lato = 1                                      # il default del motore


def gira(barre, strat=None, **kw):
    return Motore(barre, strat or Rev(), punto=PUNTO, comm_lato=COMM, esci_a_chiusura=False, **kw).gira()


def riga(t):
    return (t.qta, t.p_in, t.nome_out, t.p_out)


def test_solo_short1():
    barre = [piatta(0), barra(1, (95, 100.25, 94.75, 95)), piatta(2), barra(3, (95, 95.5, 89.5, 90))]
    tr = gira(barre)
    assert [riga(t) for t in tr] == [(1, S1, 'TP', TP)]
    assert [f[1:3] for f in tr[0].fills] == [(S1, 1)]
    assert tr[0].dollari(PUNTO, COMM) == (S1 - TP) * PUNTO - 2 * COMM


def test_short1_e_short2_in_barre_diverse():
    barre = [piatta(0), barra(1, (95, 100.25, 94.75, 95)),                 # entra la prima gamba
             barra(2, (95, 101.5, 94.75, 96)),                             # entra la seconda: 2 contratti, prima ancora aperta
             barra(3, (96, 96.5, 89.5, 90))]
    tr = gira(barre)
    assert [riga(t) for t in tr] == [(2, 100.5, 'TP', TP)]                  # prezzo medio, un solo trade per ciclo
    assert [(f[0], f[1], f[2]) for f in tr[0].fills] == [(barre[1].t, S1, 1), (barre[2].t, S2, 1)]
    assert tr[0].t_in == barre[1].t
    # i dollari del ciclo sono la somma delle due gambe, commissioni per contratto e per lato comprese
    gambe = sum((p - TP) * PUNTO - 2 * COMM for p in (S1, S2))
    assert abs(tr[0].dollari(PUNTO, COMM) - gambe) < 1e-9


def test_short1_e_short2_nella_stessa_barra():
    barre = [piatta(0), barra(1, (95, 101.5, 94.75, 96)), barra(2, (96, 96.5, 89.5, 90))]
    tr = gira(barre)
    assert [riga(t) for t in tr] == [(2, 100.5, 'TP', TP)]
    assert [f[1] for f in tr[0].fills] == [S1, S2]                         # prezzi distinti, ai rispettivi limiti


def test_stop_con_due_contratti_sull_intera_posizione():
    barre = [piatta(0), barra(1, (95, 101.5, 94.75, 96)), barra(2, (96, 106, 96, 105.5))]
    tr = gira(barre)
    assert [riga(t) for t in tr] == [(2, 100.5, 'SL', SL)]
    assert abs(tr[0].dollari(PUNTO, COMM) - ((100.5 - SL) * PUNTO * 2 - 4 * COMM)) < 1e-9


def test_stop_non_puo_scattare_con_un_solo_contratto():
    """Lo stop (105) sta sopra Short2 (101): per arrivarci il prezzo passa da Short2, quindi lo stop chiude sempre
    2 contratti, a meno che Short2 non sia gia' stato cancellato (ciclo chiuso)."""
    barre = [piatta(0), barra(1, (95, 100.25, 94.75, 96)), barra(2, (96, 106, 96, 105.5))]
    assert [riga(t) for t in gira(barre)] == [(2, 100.5, 'SL', SL)]


def test_uscita_a_tempo_con_due_contratti():
    barre = [piatta(0), barra(1, (95, 101.5, 94.75, 96)), piatta(2, 96.0), barra(3, (97, 98, 96.5, 97.5)), piatta(4, 99)]
    tr = gira(barre, Rev(flat_k=3))
    assert [riga(t) for t in tr] == [(2, 100.5, 'Flat', 97.0)]             # a mercato, all'apertura della barra 3
    assert tr[0].t_out == barre[3].t


def test_limit_residuo_cancellato_dopo_il_tp():
    """Barra 1: Short1 entra, il TP a 90 scatta nel minuto dopo e nello stesso tempo il prezzo risale sopra Short2.
    Senza la cancellazione dei residui Short2 aprirebbe un secondo ciclo nella stessa barra."""
    barre = [piatta(0), barra(1, (95, 100.25, 94.75, 95), (95, 95, 89.5, 90), (90, 101.5, 90, 101))]
    tr = gira(barre)
    assert [riga(t) for t in tr] == [(1, S1, 'TP', TP)]


def test_un_solo_ciclo_al_giorno():
    """Dopo il TP il prezzo ripassa da Short1 e Short2: niente rientri. Il giorno dopo il ciclo riparte."""
    giorno2 = 48                                                           # 24 ore dopo, in barre da 30 minuti
    barre = [piatta(0), barra(1, (95, 100.25, 94.75, 95)), barra(2, (95, 95.5, 89.5, 90)),
             barra(3, (90, 101.5, 90, 95)), barra(4, (95, 101.5, 94.5, 96)),
             piatta(giorno2), barra(giorno2 + 1, (95, 101.5, 94.75, 96)), barra(giorno2 + 2, (96, 96.5, 89.5, 90))]
    tr = gira(barre)
    assert [(t.t_in.date(), t.qta, t.nome_out) for t in tr] == \
        [(T0.date(), 1, 'TP'), ((T0 + dt.timedelta(days=1)).date(), 2, 'TP')]


def test_entrata_e_stop_nello_stesso_minuto_vince_lo_stop_dopo_l_ingresso():
    """Convenzione del motore: open -> estremo piu' vicino -> l'altro. Qui il minuto sale da 98,5 a 106: entrano
    Short1 e Short2 (a 100 e 101) e subito dopo scatta lo stop a 105, nello stesso minuto: 1 ciclo, 2 contratti."""
    barre = [piatta(0), barra(1, (99, 106, 98.5, 99))]
    tr = gira(barre)
    assert [riga(t) for t in tr] == [(2, 100.5, 'SL', SL)]
    assert tr[0].t_in == tr[0].t_out == barre[1].t


def test_gap_sopra_entrambi_i_limit_riempie_all_apertura_e_poi_lo_stop():
    barre = [piatta(0), barra(1, (104, 106, 99, 100))]                     # apre sopra S1 e S2, sale allo stop a 105
    tr = gira(barre)
    assert [riga(t) for t in tr] == [(2, 104.0, 'SL', SL)]                  # "al prezzo o meglio": 104 per entrambe


def test_default_ordine_stesso_verso_rifiutato():
    """Senza max_contratti_lato la strategia vede il motore di sempre: una sola gamba, Short2 mai eseguito."""
    barre = [piatta(0), barra(1, (95, 101.5, 94.75, 96)), barra(2, (96, 96.5, 89.5, 90))]
    tr = gira(barre, RevUno())
    assert [riga(t) for t in tr] == [(1, S1, 'TP', TP)]
    assert len(tr[0].fills) == 1


def test_default_senza_attributo_e_max_lato_esplicito():
    class Nuda:
        p = {}

        def su_barra(self, ctx):
            pass
    barre = [piatta(0), barra(1, (95, 101.5, 94.75, 96)), barra(2, (96, 96.5, 89.5, 90))]
    assert Motore(barre, Nuda(), esci_a_chiusura=False).max_lato == 1
    # il parametro del motore vale piu' dell'attributo
    assert [riga(t) for t in gira(barre, RevUno(), max_lato=2)] == [(2, 100.5, 'TP', TP)]


def test_ordine_oltre_il_massimo_rifiutato():
    class Tre(Rev):
        def su_barra(self, ctx):
            super().su_barra(ctx)
            if ctx.contratti < 3 and ctx.contratti > 0:
                ctx.sell_short('S3', 1, 101.5, 'limite')
    barre = [piatta(0), barra(1, (95, 102, 94.75, 96)), barra(2, (96, 96.5, 89.5, 90))]
    assert [riga(t) for t in gira(barre, Tre())] == [(2, 100.5, 'TP', TP)]    # max 2: il terzo non entra


def test_x10_stessi_trade_con_contratti_per_dieci():
    barre = [piatta(0), barra(1, (95, 100.25, 94.75, 95)), barra(2, (95, 101.5, 94.75, 96)), barra(3, (96, 96.5, 89.5, 90))]
    uno, dieci = gira(barre), gira(barre, molt=10)
    assert [(t.p_in, t.p_out, t.nome_out) for t in uno] == [(t.p_in, t.p_out, t.nome_out) for t in dieci]
    assert [t.qta for t in uno] == [2] and [t.qta for t in dieci] == [20]
    assert abs(dieci[0].dollari(PUNTO, COMM) - 10 * uno[0].dollari(PUNTO, COMM)) < 1e-9


def test_commissione_in_percentuale_con_gambe_a_prezzi_diversi():
    """p_in medio ponderato: la commissione in % e' la somma di quelle delle gambe."""
    t = Trade(-1, 1, T0, 100.0, 'S1')
    m = Motore([piatta(0)], Rev())
    m.ctx.trade, m.ctx.pos = t, -1
    m._aggiungi(T0, 101.0, 1, 'S2')
    t.t_out, t.p_out = T0, 90.0
    gambe = sum((p - 90.0) * 50 - 2 * 2.0 - 0.05 / 100 * (p + 90.0) * 50 for p in (100.0, 101.0))
    assert abs(t.dollari(50.0, 2.0, 0.05) - gambe) < 1e-9


def test_misura_con_contratti_per_ciclo():
    dollari = [300.0, -120.0, 800.0, -400.0] * 30
    m = misura(dollari, 100, contratti=[1, 2, 2, 1] * 30)
    assert m['contratti_medi_per_trade'] == 1.5
    assert abs(m['media_per_contratto'] - m['media_per_trade'] / 1.5) < 1e-9
    assert 'contratti_medi_per_trade' not in misura(dollari, 100)             # senza: l'output di sempre
