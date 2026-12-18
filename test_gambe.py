"""Gambe parziali / ribilanciamento (18/12/2026): dentro una sotto-posizione per nome, comprare o vendere solo una parte
della quantita' per tornare a un obiettivo, senza chiudere il trade e senza aprirne uno nuovo. Spento di default.

    .venv/bin/python -m pytest test_gambe.py
"""
import datetime as dt

import pytest

import misura
from dati import Barra
from motore import Motore

T0 = dt.datetime(2024, 1, 8, 9, 0)


def barra(k, o):
    h, l = o + 0.5, o - 0.5
    return Barra(T0 + dt.timedelta(minutes=30 * k), o, h, l, o, 1, [(o, h, l, o)])


class Piano:
    posizioni_per_nome = True
    gambe_parziali = True

    def __init__(self, piano):
        self.piano = piano

    def su_barra(self, ctx):
        for metodo, args, kw in self.piano.get(ctx.i, []):
            getattr(ctx, metodo)(*args, **kw)


BARRE = [barra(k, 100 + k) for k in range(12)]        # open 100 .. 111


def gira(piano, barre=BARRE, classe=Piano, esci=False, **kw):
    s = classe(piano)
    return Motore(barre, s, punto=1.0, comm_lato=0.0, tick=0.1, esci_a_chiusura=esci, **kw).gira()


# long: 1,0 @101 (barra 1), +0,5 @103, -0,75 @106, esce 0,75 @109
LONG = {0: [('buy', ('A', 1.0), {})], 2: [('ribilancia', ('A', 1.5), {})],
        5: [('ribilancia', ('A', 0.75), {})], 8: [('sell', ('XA',), {'da': 'A'})]}


def test_un_trade_solo_con_le_gambe_negli_eseguiti():
    tr = gira(LONG)
    assert len(tr) == 1                                        # le gambe non sono trade
    t = tr[0]
    assert [(f[1], f[2], f[3]) for f in t.fills] == [(101, 1.0, 'A'), (103, 0.5, 'A'), (106, -0.75, 'A')]
    assert [f[0] for f in t.fills] == [BARRE[1].t, BARRE[3].t, BARRE[6].t]
    assert (t.t_in, t.nome_in, t.nome_out, t.p_out) == (BARRE[1].t, 'A', 'XA', 109)
    assert t.qta == pytest.approx(0.75)                        # la quantita' chiusa all'uscita
    assert t.p_in == pytest.approx((101 * 1.0 + 103 * 0.5) / 1.5)    # media delle gambe che fanno crescere


def test_pnl_e_la_somma_di_tutti_gli_eseguiti():
    t = gira(LONG)[0]
    lordo = -101 - 0.5 * 103 + 0.75 * 106 + 0.75 * 109
    assert lordo == pytest.approx(8.75)
    assert t.lordo == pytest.approx(lordo)
    assert t.dollari(1.0, 0.0) == pytest.approx(lordo)
    assert t.volume == pytest.approx(3.0) and t.qta_eq == pytest.approx(1.5)
    assert t.punti * t.qta_eq == pytest.approx(lordo)


def test_costi_su_ogni_eseguito_commissione_fissa_e_percentuale():
    t = gira(LONG)[0]
    nozionale = 101 + 0.5 * 103 + 0.75 * 106 + 0.75 * 109
    assert nozionale == pytest.approx(313.75)
    d = t.dollari(1.0, 0.5, 0.1)
    assert d == pytest.approx(8.75 - 0.5 * 3.0 - 0.1 / 100 * 313.75)
    # un punto da 20 $: il lordo scala, la commissione fissa e la percentuale (sul controvalore in $) anche
    assert t.dollari(20.0, 0.5, 0.1) == pytest.approx(8.75 * 20 - 0.5 * 3.0 - 0.1 / 100 * 313.75 * 20)


def test_short_con_gambe_nel_verso_del_trade():
    piano = {0: [('sell_short', ('S', 2.0), {})], 2: [('ribilancia', ('S', 1.0), {})],      # cala: ricompra 1 @103
             4: [('ribilancia', ('S', 1.5), {})], 7: [('buy_to_cover', ('XS',), {'da': 'S'})]}   # cresce: vende 0,5 @105
    t = gira(piano)[0]
    assert [(f[1], f[2]) for f in t.fills] == [(101, 2.0), (103, -1.0), (105, 0.5)]
    # short: incassa 2x101, ricompra 1x103, vende 0,5x105, ricompra 1,5x108
    assert t.lordo == pytest.approx(2 * 101 - 103 + 0.5 * 105 - 1.5 * 108)
    assert t.parziali and t.volume == pytest.approx(2 + 1 + 0.5 + 1.5)


def test_solo_gambe_in_crescita_e_il_trade_di_sempre():
    """Senza gambe in calo il Trade e' quello dello scaling-in: stesse formule, stessi numeri."""
    piano = {0: [('buy', ('A', 1.0), {})], 2: [('ribilancia', ('A', 2.0), {})], 5: [('sell', ('XA',), {'da': 'A'})]}
    t = gira(piano)[0]
    assert not t.parziali and t.qta_eq == t.qta == 2.0
    assert t.p_in == pytest.approx((101 + 103) / 2)
    assert t.dollari(1.0, 0.5, 0.1) == pytest.approx((106 - 102) * 2 - 0.5 * 4 - 0.1 / 100 * (102 + 106) * 2)


def test_quantita_frazionaria_esatta():
    piano = {0: [('buy', ('A', 0.1), {})], 2: [('ribilancia', ('A', 0.3), {})], 4: [('sell', ('XA',), {'da': 'A'})]}
    t = gira(piano)[0]
    assert t.qta == pytest.approx(0.3) and t.fills[1][2] == pytest.approx(0.2)
    assert t.lordo == pytest.approx(-0.1 * 101 - 0.2 * 103 + 0.3 * 105)


def test_il_ribilanciamento_non_chiude_e_non_apre_trade():
    visti = []

    class Spia(Piano):
        def su_barra(self, ctx):
            super().su_barra(ctx)
            visti.append((ctx.i, ctx.total_trades, round(ctx.aperti['A'].qta, 6) if 'A' in ctx.aperti else None,
                          round(ctx.pos, 6)))
    gira(LONG, classe=Spia)
    assert visti[1][2:] == (1.0, 1.0) and visti[3][2:] == (1.5, 1.5) and visti[6][2:] == (0.75, 0.75)
    assert [v[1] for v in visti][:9] == [0] * 9          # nessun trade chiuso prima dell'uscita


def test_due_nomi_il_ribilanciamento_tocca_solo_il_suo():
    piano = {0: [('buy', ('A', 1.0), {}), ('buy', ('B', 2.0), {})], 2: [('ribilancia', ('A', 0.5), {})],
             5: [('sell', ('XA',), {'da': 'A'}), ('sell', ('XB',), {'da': 'B'})]}
    tr = gira(piano)
    por = {t.nome_in: t for t in tr}
    assert [f[2] for f in por['A'].fills] == [1.0, -0.5] and [f[2] for f in por['B'].fills] == [2.0]
    assert por['B'].dollari(1.0, 0.0) == pytest.approx(2 * (106 - 101))


def test_ribilancia_non_fa_niente_se_non_aperta_o_se_uguale():
    piano = {0: [('ribilancia', ('A', 1.0), {})],                      # non aperta
             1: [('buy', ('A', 1.0), {})], 3: [('ribilancia', ('A', 1.0), {})],      # gia' a quel livello
             5: [('sell', ('XA',), {'da': 'A'}), ('ribilancia', ('A', 2.0), {})],   # uscita prima: poi non e' aperta
             7: [('ribilancia', ('A', 2.0), {})]}
    tr = gira(piano)
    assert len(tr) == 1 and len(tr[0].fills) == 1 and tr[0].qta == 1.0
    assert Motore(BARRE, Piano({}), esci_a_chiusura=False).ctx.aperti == {}


def test_con_molt_la_quantita_obiettivo_scala():
    t = gira(LONG, molt=10)[0]
    assert [f[2] for f in t.fills] == pytest.approx([10.0, 5.0, -7.5]) and t.qta == pytest.approx(7.5)
    assert t.lordo == pytest.approx(87.5)


def test_ribilancia_alla_chiusura():
    piano = {0: [('buy', ('A', 1.0), {})], 2: [('ribilancia', ('A', 0.5), {'tipo': 'chiusura'})],
             5: [('sell', ('XA',), {'da': 'A'})]}
    t = gira(piano)[0]
    assert t.fills[1][0] == BARRE[2].t and t.fills[1][1] == BARRE[2].c and t.fills[1][2] == -0.5


# ------------------------------------------------------------------ spento di default, rifiuti

def test_spento_di_default():
    class Nuda(Piano):
        gambe_parziali = False
    with pytest.raises(ValueError, match='gambe_parziali'):
        gira({0: [('buy', ('A', 1.0), {})], 1: [('ribilancia', ('A', 2.0), {})]}, classe=Nuda)
    m = Motore(BARRE, Nuda({}), esci_a_chiusura=False)
    assert m.gambe is False and m.ctx.gambe is False


def test_richiede_posizioni_per_nome():
    class SenzaNome(Piano):
        posizioni_per_nome = False
    with pytest.raises(ValueError, match='posizioni_per_nome'):
        Motore(BARRE, SenzaNome({}), esci_a_chiusura=False)
    assert Motore(BARRE, SenzaNome({}), esci_a_chiusura=False, gambe=False).gambe is False


@pytest.mark.parametrize('qta,tipo', [(0, 'mercato'), (-1, 'mercato'), (1, 'stop')])
def test_ordini_non_validi(qta, tipo):
    with pytest.raises(ValueError):
        gira({0: [('buy', ('A', 1.0), {})], 1: [('ribilancia', ('A', qta), {'tipo': tipo})]})


# ------------------------------------------------------------------ EOD e FINE chiudono tutte le gambe

def test_eod_chiude_la_quantita_corrente_con_le_gambe():
    piano = {0: [('buy', ('A', 1.0), {})], 2: [('ribilancia', ('A', 0.5), {})]}
    tr = gira(piano, barre=BARRE[:6], esci=True)
    t = tr[0]
    assert len(tr) == 1 and t.nome_out == 'EOD' and t.p_out == BARRE[5].c
    assert t.qta == pytest.approx(0.5) and t.lordo == pytest.approx(-101 + 0.5 * 103 + 0.5 * BARRE[5].c)


def test_fine_chiude_tutte_le_sotto_posizioni_con_le_loro_gambe():
    piano = {0: [('buy', ('A', 1.0), {}), ('buy', ('B', 1.0), {})], 2: [('ribilancia', ('B', 2.0), {})]}
    tr = gira(piano, barre=BARRE[:6], esci=False)
    assert [(t.nome_in, t.nome_out, round(t.qta, 6)) for t in tr] == [('A', 'FINE', 1.0), ('B', 'FINE', 2.0)]
    assert tr[1].lordo == pytest.approx(-101 - 103 + 2 * BARRE[5].c)


def test_dal_riscaldamento_niente_ribilanciamenti():
    t = Motore(BARRE, Piano(LONG), punto=1.0, tick=0.1, esci_a_chiusura=False).gira(BARRE[4].t)
    assert t == []                                                   # ingresso nel riscaldamento: niente, nemmeno gambe


# ------------------------------------------------------------------ misura: le gambe non sono trade

def test_misura_le_gambe_non_sono_trade():
    dollari = [5.0, -2.0, 3.0, -1.0, 4.0]
    base = misura.misura(dollari, 50)
    con = misura.misura(dollari, 50, contratti=[1.5] * 5, gambe=[2, 0, 3, 1, 4])
    for k in ('trade', 'trade_al_giorno', 'wr', 'rr', 't', 'media_per_trade'):
        assert con[k] == base[k]
    assert con['trade'] == 5 and con['trade_al_giorno'] == 0.1
    assert con['gambe'] == 10 and con['gambe_per_trade'] == 2.0
    assert 'gambe' not in base and 'gambe' not in misura.misura(dollari, 50, contratti=[1] * 5)


def test_misura_strategia_conta_le_gambe_a_parte(monkeypatch):
    import esegui

    reg = {'simbolo': 'X', 'tf': (1,), 'punto': 1.0, 'comm_lato': 0.0, 'classe': Piano}
    tr = gira(LONG) + gira({0: [('sell_short', ('S', 1.0), {})], 2: [('buy_to_cover', ('XS',), {'da': 'S'})]})
    monkeypatch.setattr(esegui, 'gira', lambda *a, **k: (tr, {}, reg))
    import dati
    monkeypatch.setattr(dati, 'barre', lambda *a, **k: [barra(0, 100)])
    m = misura.misura_strategia('x')
    assert m['trade'] == 2 and m['gambe'] == 2 and m['gambe_per_trade'] == 1.0 and m['contratti_medi_per_trade'] == 1.25
