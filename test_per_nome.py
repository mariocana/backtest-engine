"""Posizioni per nome d'ingresso (18/12/2026): piu' trade aperti insieme sullo stesso simbolo, uscite per
sotto-modello (From Entry di MultiCharts), un Trade per ogni coppia ingresso/uscita, quantita' frazionaria.
Spento di default: il motore di sempre.

    .venv/bin/python -m pytest test_per_nome.py
"""
import datetime as dt

import pytest

from dati import Barra
from motore import Motore

T0 = dt.datetime(2024, 1, 8, 9, 0)


def barra(k, o, c=None):
    c = o if c is None else c
    h, l = max(o, c) + 0.5, min(o, c) - 0.5
    return Barra(T0 + dt.timedelta(minutes=30 * k), o, h, l, c, 1, [(o, h, l, c)])


class Piu:
    """Mette gli ordini scritti in `piano[i]` (alla chiusura della barra i): lista di (metodo, args, kwargs)."""
    def __init__(self, piano, per_nome=True):
        self.piano = piano
        self.posizioni_per_nome = per_nome

    def su_barra(self, ctx):
        for metodo, args, kw in self.piano.get(ctx.i, []):
            getattr(ctx, metodo)(*args, **kw)


def gira(barre, piano, per_nome=True, **kw):
    return Motore(barre, Piu(piano, per_nome), punto=1.0, comm_lato=0.0, tick=0.1, esci_a_chiusura=False, **kw).gira()


def riga(t):
    return (t.nome_in, t.qta, t.p_in, t.nome_out, t.p_out)


BARRE = [barra(k, 100 + k) for k in range(10)]        # open 100 .. 109


def test_due_ingressi_aperti_insieme_uscite_per_nome():
    piano = {0: [('buy', ('DC5', 0.5), {}), ('buy', ('DC10', 0.25), {})],
             3: [('sell', ('XDC5',), {'da': 'DC5'})],          # chiude solo DC5: DC10 resta
             6: [('sell', ('XDC10',), {'da': 'DC10'})]}
    tr = gira(BARRE, piano)
    assert [riga(t) for t in tr] == [('DC5', 0.5, 101, 'XDC5', 104), ('DC10', 0.25, 101, 'XDC10', 107)]
    assert tr[0].t_out < tr[1].t_out and tr[1].t_in < tr[0].t_out        # i due trade si sovrappongono nel tempo


def test_ingresso_con_lo_stesso_nome_ignorato_nomi_diversi_si_sommano():
    piano = {0: [('buy', ('A', 1), {})], 1: [('buy', ('A', 2), {}), ('buy', ('B', 3), {})]}
    ctxs = []

    class Spia(Piu):
        def su_barra(self, ctx):
            super().su_barra(ctx)
            ctxs.append((ctx.i, ctx.pos, sorted(ctx.aperti), ctx.market_position))
    m = Motore(BARRE[:4], Spia(piano), punto=1.0, comm_lato=0.0, tick=0.1, esci_a_chiusura=False)
    tr = m.gira()
    assert [riga(t) for t in tr] == [('A', 1, 101, 'FINE', 103), ('B', 3, 102, 'FINE', 103)]   # A=1: il secondo A ignorato
    assert (3, 4, ['A', 'B'], 1) == ctxs[3]


def test_sell_senza_da_chiude_tutte_una_per_una():
    piano = {0: [('buy', ('A', 1), {}), ('buy', ('B', 2), {})], 4: [('sell', ('Tutto',), {})]}
    tr = gira(BARRE, piano)
    assert [riga(t) for t in tr] == [('A', 1, 101, 'Tutto', 105), ('B', 2, 101, 'Tutto', 105)]


def test_uscita_su_nome_non_aperto_non_fa_niente_e_rientro_dopo_l_uscita():
    piano = {0: [('buy', ('A', 1), {})], 1: [('sell', ('X',), {'da': 'B'})],           # B non esiste: ignorata
             3: [('sell', ('XA',), {'da': 'A'})], 5: [('buy', ('A', 2), {})]}
    tr = gira(BARRE, piano)
    assert [riga(t) for t in tr] == [('A', 1, 101, 'XA', 104), ('A', 2, 106, 'FINE', 109)]


def test_fine_dati_e_eod_chiudono_tutto_con_i_nomi_d_ingresso():
    piano = {0: [('buy', ('A', 1), {})], 2: [('buy', ('B', 1.5), {})]}
    tr = gira(BARRE, piano)
    assert [(t.nome_in, t.nome_out, t.p_out) for t in tr] == [('A', 'FINE', 109), ('B', 'FINE', 109)]
    eod = Motore(BARRE, Piu(piano), punto=1.0, comm_lato=0.0, tick=0.1, esci_a_chiusura=True).gira()
    assert [(t.nome_in, t.nome_out) for t in eod] == [('A', 'EOD'), ('B', 'EOD')]


def test_trade_in_ordine_d_ingresso_e_dollari_con_quantita_frazionaria():
    piano = {0: [('buy', ('LUNGO', 0.125), {})], 1: [('buy', ('CORTO', 0.5), {})],
             2: [('sell', ('XC',), {'da': 'CORTO'})], 8: [('sell', ('XL',), {'da': 'LUNGO'})]}
    tr = gira(BARRE, piano, comm_pct=0.05)
    assert [t.nome_in for t in tr] == ['LUNGO', 'CORTO']                 # ordinati per ingresso, non per uscita
    c = tr[1]
    assert c.dollari(1.0, 0.0, 0.05) == pytest.approx((c.p_out - c.p_in) * 0.5 - 0.0005 * (c.p_in + c.p_out) * 0.5)
    assert tr[0].qta == 0.125


def test_molt_scala_ogni_quantita():
    piano = {0: [('buy', ('A', 0.05), {}), ('buy', ('B', 0.2), {})]}
    tr = gira(BARRE[:3], piano, molt=10)
    assert [t.qta for t in tr] == [pytest.approx(0.5), pytest.approx(2.0)]


def test_ordine_stop_per_nome_scatta_solo_sul_suo():
    piano = {0: [('buy', ('A', 1), {}), ('buy', ('B', 1), {})],
             1: [('sell', ('SA',), {'da': 'A', 'prezzo': 100.2, 'tipo': 'stop'})]}
    barre = [barra(0, 100), barra(1, 101), barra(2, 101, 99), barra(3, 99)]
    tr = gira(barre, piano)
    assert [(t.nome_in, t.nome_out) for t in tr] == [('A', 'SA'), ('B', 'FINE')]
    assert tr[0].p_out == pytest.approx(100.2)


def test_escursioni_di_ogni_sotto_posizione():
    piano = {0: [('buy', ('A', 1), {})], 2: [('buy', ('B', 1), {})]}
    barre = [barra(0, 100), barra(1, 100), barra(2, 100), barra(3, 100, 110), barra(4, 110, 95)]
    a, b = gira(barre, piano)
    assert a.su == pytest.approx(10.5) and a.giu == pytest.approx(-5.5)
    assert b.su == pytest.approx(10.5) and b.giu == pytest.approx(-5.5)


def test_non_si_combina_con_scaling_in_ne_con_set_stop_loss():
    class S(Piu):
        max_contratti_lato = 2
    with pytest.raises(ValueError):
        Motore(BARRE, S({}), esci_a_chiusura=False)
    ctx = Motore(BARRE, Piu({}), esci_a_chiusura=False).ctx
    with pytest.raises(ValueError):
        ctx.set_stop_loss(5)
    with pytest.raises(ValueError):
        ctx.set_profit_target(5)


def test_default_spento_sell_chiude_tutto_e_niente_piramidi():
    """Senza il flag il motore e' quello di sempre: un solo trade, il secondo buy ignorato, sell chiude la posizione."""
    piano = {0: [('buy', ('A', 1), {}), ('buy', ('B', 2), {})], 3: [('sell', ('X',), {})]}
    tr = gira(BARRE, piano, per_nome=False)
    assert [riga(t) for t in tr] == [('A', 1, 101, 'X', 104)]
    m = Motore(BARRE, Piu({}, per_nome=False), esci_a_chiusura=False)
    assert m.per_nome is False and m.ctx.aperti == {}
