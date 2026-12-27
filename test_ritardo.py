"""Il ritardo di una barra (ritardo.py) su barre costruite a mano. Barre da 5 minuti, un solo minuto dentro."""
import datetime as dt

import pytest

import ritardo
from dati import Barra
from motore import Motore

G0 = dt.datetime(2024, 1, 2, 9, 0)


def barre(forme, giorno=G0, passo=5):
    """forme: (open, high, low, close) una dopo l'altra."""
    out = []
    for i, (o, h, l, c) in enumerate(forme):
        t = giorno + dt.timedelta(minutes=passo * (i + 1))
        out.append(Barra(t, o, h, l, c, 10, [(o, h, l, c)], t - dt.timedelta(minutes=passo - 1)))
    return out


def piatta(p):
    return (p, p + 0.25, p - 0.25, p)


def retta(a, b):
    return (a, max(a, b) + 0.25, min(a, b) - 0.25, b)


def gira(cls, bb, rit=False, **kw):
    s = cls()
    m = (ritardo.MotoreRitardo if rit else Motore)(bb, s, punto=1.0, **kw)
    return m.gira(), s, m


def dollari(trade):
    return [t.dollari(1.0, 0.1) for t in trade]


class Segnale:
    """Entra a mercato quando la barra e' il segnale (close - open == 1) ed esce dopo `tieni` barre in posizione."""
    tieni = 3

    def __init__(self):
        self.dentro = 0

    def su_barra(self, ctx):
        b = ctx.b()
        if ctx.market_position == 0:
            self.dentro = 0
            if b.c - b.o == 1:
                ctx.buy('E')
        else:
            self.dentro += 1
            if self.dentro >= self.tieni:
                ctx.sell('X')


class Lenta(Segnale):
    tieni = 15


def serie_prima_barra(n=20):
    """Tutto il vantaggio e' nella barra dopo il segnale: +20, poi piatto."""
    out = []
    for _ in range(n):
        out += [retta(100, 101), retta(101, 121), piatta(121), piatta(121), piatta(121), piatta(121),
                retta(121, 100), piatta(100)]
    return barre(out)


def serie_lenta(n=10):
    """Il vantaggio arriva piano: +2 a barra per 20 barre."""
    out = []
    for _ in range(n):
        out += [retta(100, 101)] + [retta(101 + 2 * i, 103 + 2 * i) for i in range(20)]
        out += [retta(141, 100), piatta(100), piatta(100)]
    return barre(out)


def _confronto(cls, bb, **kw):
    a, _, _ = gira(cls, bb, **kw)
    b, _, m = gira(cls, bb, True, **kw)
    return ritardo.confronto(dollari(a), dollari(b), m.conta)


def test_vantaggio_tutto_nella_prima_barra_crolla():
    r = _confronto(Segnale, serie_prima_barra(), esci_a_chiusura=False)
    assert r['esito'] == 'misurato' and r['normale']['trade'] == r['ritardato']['trade'] == 20
    assert r['normale']['netto'] == pytest.approx(20 * 19.8) and r['ritardato']['netto'] < 0 and r['resta_pct'] < 0
    assert r['ingressi'] == {'rinviati': 20, 'eseguiti': 20, 'sessione': 0, 'segnale': 0, 'prezzo': 0}


def test_vantaggio_lento_regge():
    r = _confronto(Lenta, serie_lenta(), esci_a_chiusura=False)
    assert r['esito'] == 'misurato' and r['ritardato']['trade'] == 10 and 90 < r['resta_pct'] < 100


def test_il_motore_normale_resta_quello():
    bb = serie_prima_barra(3)
    a, _, _ = gira(Segnale, bb)
    gira(Segnale, bb, True)                       # il controllo non lascia niente nelle barre condivise
    b, _, _ = gira(Segnale, bb)
    assert [repr(t) for t in a] == [repr(t) for t in b]


def test_ingresso_a_mercato_una_barra_dopo_e_contatori_della_regola():
    """Chi conta gli ordini mandati (VaultBreak, Overnight Bias) non li riemette mentre aspetta."""
    class Conta:
        def __init__(self):
            self.mandati, self.visti = 0, []

        def su_barra(self, ctx):
            self.visti.append((ctx.market_position, ctx.entry_price))
            if ctx.market_position == 0 and self.mandati < 2 and ctx.b().c > 100:
                ctx.buy('E')
                self.mandati += 1

    bb = barre([retta(100, 101), retta(102, 103), retta(104, 105), retta(106, 107)])
    a, sa, _ = gira(Conta, bb)
    b, sb, _ = gira(Conta, bb, True)
    assert (a[0].t_in, a[0].p_in) == (bb[1].t, 102) and (b[0].t_in, b[0].p_in) == (bb[2].t, 104)
    assert sa.mandati == sb.mandati == 1
    assert sb.visti[1] == (1, 102) and sb.visti[2] == (1, 104)       # in attesa: la posizione in orario; poi la vera


def test_stop_ripetuto_conta_da_quando_scatta():
    """Lo stop e' piazzato a ogni barra: accodare l'ordine non ritarderebbe niente."""
    class Rottura:
        def su_barra(self, ctx):
            if ctx.market_position == 0 and ctx.total_trades == 0:
                ctx.buy('S', 1, 110.0, 'stop')

    bb = barre([piatta(100), piatta(100), retta(100, 115), retta(115, 118), piatta(118)])
    a, _, _ = gira(Rottura, bb)
    b, _, m = gira(Rottura, bb, True)
    assert (a[0].t_in, a[0].p_in) == (bb[2].t, 110)
    assert (b[0].t_in, b[0].p_in) == (bb[3].t, 115) and m.conta['eseguiti'] == 1      # gia' oltre: all'apertura
    # il prezzo torna sotto: l'ordine non scatta, l'ingresso e' perso
    bb = barre([piatta(100), retta(100, 112), retta(105, 104), piatta(104)])
    b, _, m = gira(Rottura, bb, True)
    assert not b and m.conta == {'rinviati': 1, 'eseguiti': 0, 'sessione': 0, 'segnale': 0, 'prezzo': 1}


def test_limite_resta_un_limite():
    class Compra:
        def su_barra(self, ctx):
            if ctx.market_position == 0 and ctx.total_trades == 0:
                ctx.buy('L', 1, 95.0, 'limite')

    bb = barre([piatta(100), retta(100, 94), retta(97, 99), piatta(99)])
    b, _, m = gira(Compra, bb, True)
    assert not b and m.conta['prezzo'] == 1                         # in X+1 non torna al limite: mai peggio di 95
    bb = barre([piatta(100), retta(100, 94), retta(93, 99), piatta(99)])
    b, _, _ = gira(Compra, bb, True)
    assert b[0].p_in == 93


def test_protezioni_messe_con_l_ingresso_viaggiano_con_lui():
    """Come OBO-L-SL0: stop nella stessa chiamata dell'ingresso, attivo gia' nella barra d'ingresso."""
    class Protetta:
        def __init__(self):
            self.fatto = False

        def su_barra(self, ctx):
            if not self.fatto:
                ctx.buy('E')
                ctx.sell('SL0', 95.0, 'stop')
                self.fatto = True

    bb = barre([piatta(100), retta(100, 101), retta(101, 90), piatta(90)])
    b, _, _ = gira(Protetta, bb, True)
    assert (b[0].t_in, b[0].t_out, b[0].p_out, b[0].nome_out) == (bb[2].t, bb[2].t, 95, 'SL0')


@pytest.mark.parametrize('tipo', ['mercato', 'chiusura'])
def test_le_uscite_decise_sul_prezzo_in_orario_non_toccano_l_ingresso_vero(tipo):
    """Come DPB: target e stop = entry_price +/- N, emessi da quando e' in posizione. In attesa il prezzo e' quello
    in orario: senza scartarli il trade ritardato uscirebbe nella sua barra d'ingresso, dove in orario non c'erano."""
    class Target:
        def su_barra(self, ctx):
            if ctx.i == 0:
                ctx.buy('E', tipo=tipo)
            if ctx.market_position == 1:
                ctx.sell('TP', ctx.entry_price + 5, 'limite')
                ctx.sell('SL', ctx.entry_price - 50, 'stop')

    bb = barre([piatta(100), retta(100, 112), retta(112, 130), retta(130, 131), piatta(150), piatta(150)])
    a, _, _ = gira(Target, bb, esci_a_chiusura=False)
    b, _, _ = gira(Target, bb, True, esci_a_chiusura=False)
    assert b[0].t_in == bb[bb.index(next(x for x in bb if x.t == a[0].t_in)) + 1].t
    assert b[0].t_out > b[0].t_in and b[0].p_out >= b[0].p_in + 5


def test_protezioni_dell_ingresso_alla_chiusura_viaggiano_con_lui():
    class Protetta:
        def su_barra(self, ctx):
            if ctx.i == 0:
                ctx.buy('C', tipo='chiusura')
                ctx.sell('SL0', 95.0, 'stop')

    bb = barre([piatta(100), piatta(101), retta(101, 90), piatta(90)])
    b, _, _ = gira(Protetta, bb, True, esci_a_chiusura=False)
    assert (b[0].t_in, b[0].t_out, b[0].p_out) == (bb[1].t, bb[2].t, 95)


def test_set_stop_loss_attivo_nella_barra_d_ingresso():
    class Stop:
        def su_barra(self, ctx):
            ctx.set_stop_loss(5)
            if ctx.i == 0:
                ctx.buy('E')

    bb = barre([piatta(100), retta(100, 101), retta(101, 90), piatta(90)])
    b, _, _ = gira(Stop, bb, True)
    assert (b[0].t_in, b[0].t_out, b[0].p_out) == (bb[2].t, bb[2].t, 96)


def test_inversione_chiude_subito_e_apre_dopo():
    class Gira:
        def su_barra(self, ctx):
            if ctx.i == 0:
                ctx.buy('L')
            if ctx.i == 3:
                ctx.sell_short('S')

    bb = barre([piatta(100), piatta(101), piatta(102), piatta(103), piatta(104), piatta(105), piatta(106)])
    a, _, _ = gira(Gira, bb, esci_a_chiusura=False)
    b, _, _ = gira(Gira, bb, True, esci_a_chiusura=False)
    assert (a[0].t_out, a[0].p_out) == (b[0].t_out, b[0].p_out) == (bb[4].t, 104)      # l'uscita non aspetta
    assert (a[1].t_in, b[1].t_in) == (bb[4].t, bb[5].t)


def test_this_bar_on_close_alla_chiusura_dopo():
    class Chiusura:
        def su_barra(self, ctx):
            if ctx.i == 1:
                ctx.buy('C', tipo='chiusura')
            if ctx.i == 4:
                ctx.sell('X')

    bb = barre([piatta(100), piatta(101), piatta(102), piatta(103), piatta(104), piatta(105)])
    a, _, _ = gira(Chiusura, bb, esci_a_chiusura=False)
    b, _, m = gira(Chiusura, bb, True, esci_a_chiusura=False)
    assert (a[0].t_in, a[0].p_in) == (bb[1].t, 101) and (b[0].t_in, b[0].p_in) == (bb[2].t, 102)
    assert m.conta['eseguiti'] == 1


def test_uscita_gia_chiesta_l_ingresso_decade_e_non_si_danno_numeri():
    """Tiene una barra sola: con il ritardo non c'e' piu' niente da misurare."""
    class Una(Segnale):
        tieni = 1

    r = _confronto(Una, serie_prima_barra(), esci_a_chiusura=False)
    assert r['esito'] == 'non verificabile' and 'dura meno' in r['motivo']
    assert r['ingressi']['segnale'] == 20 and 'ritardato' not in r and 'resta_pct' not in r


def test_ingresso_oltre_la_sessione_decade():
    class Penultima:
        def su_barra(self, ctx):
            if ctx.b().ora == 910:                # seconda di tre barre del giorno
                ctx.buy('E')

    bb = [b for g in range(3) for b in barre([piatta(100), piatta(101), piatta(102)], G0 + dt.timedelta(days=g))]
    a, _, _ = gira(Penultima, bb)
    b, _, m = gira(Penultima, bb, True)
    assert len(a) == 3 and not b and m.conta['sessione'] == 2     # il terzo non ha nessuna barra dopo nei dati
    r = ritardo.confronto(dollari(a), dollari(b), m.conta)
    assert r['esito'] == 'non verificabile' and '2 a sessione finita' in r['motivo']
    # chi tiene la notte non perde niente
    b, _, m = gira(Penultima, bb, True, esci_a_chiusura=False)
    assert m.conta['sessione'] == 0 and len(b) == 1


@pytest.mark.parametrize('attributo,valore', [('posizioni_per_nome', True), ('max_contratti_lato', 3),
                                              ('gambe_parziali', True)])
def test_non_applicabile(attributo, valore):
    cls = type('S', (Segnale,), {attributo: valore})
    assert ritardo.non_applicabile(cls) and ritardo.non_applicabile(Segnale) is None


def test_netto_normale_non_positivo_niente_percentuale():
    r = ritardo.confronto([-5.0, 1.0], [-6.0, 1.0],
                          {'rinviati': 2, 'eseguiti': 2, 'sessione': 0, 'segnale': 0, 'prezzo': 0})
    assert r['esito'] == 'misurato' and r['resta_pct'] is None
