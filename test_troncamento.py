"""python3 -m unittest discover -s backtest-engine -p test_troncamento.py -v

Il test di troncamento sul percorso del Lab (lab.esecutore: codice come testo, CSV a 1 minuto finti): strategie che
barano apposta devono fallire, quelle pulite passare."""
import datetime as dt, json, os, random, tempfile, unittest
from pathlib import Path

import dati
import troncamento
from lab import esecutore

CHIAVI = {'esito', 'tagli', 'date_tagli', 'non_coincidono', 'prima_differenza', 'motivo'}

TESTA = '''import datetime as dt
DEFAULT = {}
_CACHE = {}


class S:
    def __init__(self, *altre, **inp):
        self.altre = altre
        self.extra = inp.get('extra')
        self.p = {}
        self.mem = None
        self.j = 0
'''

# ---- chi bara

BARRA_DOPO = '''
    def su_barra(self, ctx):
        b = ctx.b()
        if b.ora == 1000 and ctx.i + 1 < len(ctx.barre) and ctx.barre[ctx.i + 1].c > b.c:
            ctx.buy('X.L')
        if b.ora == 1100:
            ctx.sell('X.Flat')
'''

NORMALIZZA = '''
    def su_barra(self, ctx):
        b = ctx.b()
        if self.mem is None:
            c = [x.c for x in ctx.barre]
            self.mem = (min(c), max(c))
        z = (b.c - self.mem[0]) / (self.mem[1] - self.mem[0])
        if b.ora == 1000:
            (ctx.buy if z < 0.5 else ctx.sell_short)('X')
        if b.ora == 1100:
            ctx.sell('X.Flat')
            ctx.buy_to_cover('X.Flat')
'''

ORARIA_APERTA = '''
    def su_barra(self, ctx):
        b, h = ctx.b(), self.altre[0]
        while self.j < len(h) and h[self.j].t < b.t:
            self.j += 1
        if b.ora == 1030 and self.j < len(h):     # la barra da 60 minuti delle 11:00, non ancora chiusa
            (ctx.buy if h[self.j].c > b.c else ctx.sell_short)('X')
        if b.ora == 1200:
            ctx.sell('X.Flat')
            ctx.buy_to_cover('X.Flat')
'''

CACHE_DI_MODULO = '''
    def su_barra(self, ctx):
        b = ctx.b()
        if 'medio' not in _CACHE:                 # calcolata una volta su tutta la serie, e tenuta nel modulo
            _CACHE['medio'] = sum(x.c for x in ctx.barre) / len(ctx.barre)
        if b.ora == 1000:
            (ctx.buy if b.c < _CACHE['medio'] else ctx.sell_short)('X')
        if b.ora == 1100:
            ctx.sell('X.Flat')
            ctx.buy_to_cover('X.Flat')
'''

SERIE_IN_PIU = '''
    def su_barra(self, ctx):
        b, x = ctx.b(), self.extra['x']
        dopo = x.get(b.t + dt.timedelta(minutes=1))
        if b.ora == 1000 and dopo and dopo['v'] > 0:
            ctx.buy('X.L')
        if b.ora == 1100:
            ctx.sell('X.Flat')
'''

ORDINE_NON_ESEGUITO = '''
    def su_barra(self, ctx):
        b = ctx.b()
        if self.mem is None:
            self.mem = max(x.h for x in ctx.barre)
        if b.ora == 1000:
            ctx.buy('X.L')
        if b.ora == 1100:
            ctx.sell('X.Flat')
        if b.ora == 1200:                         # un limite che non scatta mai, a un prezzo che sa del futuro
            ctx.buy('X.lontano', 1, self.mem - 5000, 'limite')
'''

# alle 10:00 decide guardando l'apertura della barra dopo, poi ripete lo stesso limite a ogni barra: il taglio
# deve cadere dove si decide, non sull'ultima ripetizione prima dell'eseguito. {SALTA} e' la condizione per non entrare
def _limite_ripetuto(salta):
    return '''
    def su_barra(self, ctx):
        b = ctx.b()
        if b.ora == 1000 and not ctx.market_position and ctx.i + 1 < len(ctx.barre):
            E = b.c - 6
            self.mem = None if ''' + salta + ''' else E
        if ctx.market_position or b.ora >= 1100:
            self.mem = None
        if self.mem is not None:
            ctx.buy('X.L', 1, self.mem, 'limite')
        if ctx.market_position and b.ora >= 1200:
            ctx.sell('X.Flat')
'''


LIMITE_BARA = _limite_ripetuto('ctx.barre[ctx.i + 1].o <= E - 50')     # l'apertura che non esiste ancora
LIMITE_PULITO = _limite_ripetuto('b.o <= E - 50')                      # quella di adesso

LIMITE_SHORT_BARA = LIMITE_BARA.replace('E = b.c - 6', 'E = b.c + 6').replace('.o <= E - 50', '.o >= E + 50') \
    .replace('ctx.buy(', 'ctx.sell_short(').replace("ctx.sell('X.Flat')", "ctx.buy_to_cover('X.Flat')")

# si arma guardando avanti, poi il limite si sposta a ogni barra: di ordini uguali non ce ne sono
LIMITE_MOBILE_BARA = '''
    def su_barra(self, ctx):
        b = ctx.b()
        if b.ora == 1000 and not ctx.market_position and ctx.i + 1 < len(ctx.barre):
            self.mem = None if ctx.barre[ctx.i + 1].o <= b.c - 50 else (b.c - 6, 0)
        if ctx.market_position or b.ora >= 1100:
            self.mem = None
        if self.mem is not None:
            E, n = self.mem
            self.mem = (E, n + 1)
            ctx.buy('X.L', 1, E - n % 4 * 0.25, 'limite')
        if ctx.market_position and b.ora >= 1200:
            ctx.sell('X.Flat')
'''

# lo stesso per l'uscita: uno stop deciso guardando avanti e ripetuto
STOP_BARA = '''
    def su_barra(self, ctx):
        b = ctx.b()
        if b.ora == 1000:
            ctx.buy('X.L')
        if ctx.market_position and self.mem is None and ctx.i + 1 < len(ctx.barre):
            self.mem = b.c - (3 if ctx.barre[ctx.i + 1].o > b.c - 50 else 30)
        if ctx.market_position:
            ctx.sell('X.SL', self.mem, 'stop')
        else:
            self.mem = None
        if b.ora >= 1200:
            ctx.sell('X.Flat')
'''

STOP_PULITO = STOP_BARA.replace('ctx.barre[ctx.i + 1].o', 'b.o')

# ---- chi e' pulito

PULITA = '''
    def su_barra(self, ctx):
        b = ctx.b()
        nxt = ctx.barre[ctx.i + 1] if ctx.i + 1 < len(ctx.barre) else None
        ultima = nxt is None or nxt.ini - b.t > dt.timedelta(minutes=30)     # solo l'ora della barra dopo
        if b.ora == 1000:
            prima = ctx.barre[ctx.i - 30].c
            (ctx.buy if b.c > prima else ctx.sell_short)('X')
        if ctx.market_position:
            ctx.sell('X.SL', ctx.entry_price - 40, 'stop')
            ctx.buy_to_cover('X.SL', ctx.entry_price + 40, 'stop')
        if ultima:
            ctx.sell('X.Flat')
            ctx.buy_to_cover('X.Flat')
'''

# notte: la posizione resta aperta per giorni, quindi ci sono tagli con la posizione aperta
PULITA_NOTTE = '''
    def su_barra(self, ctx):
        b, h = ctx.b(), self.altre[0]
        while self.j + 1 < len(h) and h[self.j + 1].t <= b.t:        # solo barre da 240 minuti chiuse
            self.j += 1
        if b.ora == 1000 and not ctx.market_position and self.j > 2:
            (ctx.buy if h[self.j].c > h[self.j - 2].c else ctx.sell_short)('X')
        if b.ora == 1400 and ctx.market_position and (b.data - ctx.trade.t_in.date()).days >= 6:
            ctx.sell('X.Flat')
            ctx.buy_to_cover('X.Flat')
'''

# conta i minuti della barra da 10 minuti per sapere quando e' chiusa: quanti sono e' calendario, non prezzo
CONTA_MINUTI = '''
    def su_barra(self, ctx):
        b, h = ctx.b(), self.altre[0]
        self.mem = (self.mem or 0) + 1
        if self.j < len(h) and self.mem >= len(h[self.j].sub):
            x, self.j, self.mem = h[self.j], self.j + 1, 0
            if 900 <= b.ora < 1400:
                (ctx.buy if x.c > x.o else ctx.sell_short)('X')
        if b.ora >= 1450:
            ctx.sell('X.Flat')
            ctx.buy_to_cover('X.Flat')
'''

GAMBE = '''
    posizioni_per_nome = True
    gambe_parziali = True

    def su_barra(self, ctx):
        b = ctx.b()
        if b.ora == 1000:
            if 'A' not in ctx.aperti:
                ctx.buy('A', 2.0, tipo='chiusura')
            elif b.data.weekday() == 4:
                ctx.sell('A.Flat', da='A')
            else:
                ctx.ribilancia('A', 1.0 + b.data.weekday() / 4)
'''

# legge ventimila barre avanti: nei dati tagliati non ci sono e si ferma
SI_FERMA = '''
    def su_barra(self, ctx):
        b = ctx.b()
        ctx.barre[max(ctx.i, 55000)]              # c'e' solo con i dati completi
        if b.ora == 1000:
            ctx.buy('X.L')
        if b.ora == 1100:
            ctx.sell('X.Flat')
'''

MAI = '''
    def su_barra(self, ctx):
        pass
'''


def _scrivi_dati(cartella):
    """1 minuto, 08:31-15:00 nei giorni feriali, da dicembre 2019 a giugno 2020; e una serie in piu' x."""
    rng = random.Random(1)
    righe, extra = ['date,time,open,high,low,close,volume'], ['date,time,v']
    giorno, p = dt.date(2019, 12, 2), 3000.0
    while giorno <= dt.date(2020, 6, 30):
        if giorno.weekday() < 5:
            for m in range(8 * 60 + 31, 15 * 60 + 1):
                o = p
                p = o + rng.randint(-8, 8) * 0.25
                h, l = max(o, p) + rng.randint(0, 4) * 0.25, min(o, p) - rng.randint(0, 4) * 0.25
                d, hm = giorno.strftime('%Y%m%d'), '%d' % (m // 60 * 100 + m % 60)
                righe.append(f'{d},{hm},{o},{h},{l},{p},{rng.randint(1, 50)}')
                extra.append(f'{d},{hm},{rng.choice((-1, 1))}')
        giorno += dt.timedelta(days=1)
    (cartella / 'multicharts').mkdir()
    (cartella / 'multicharts' / 'NQ_1min.csv').write_text('\n'.join(righe) + '\n')
    (cartella / 'multicharts' / 'NQ_x.csv').write_text('\n'.join(extra) + '\n')


class Troncamento(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        radice = Path(cls.tmp.name)
        _scrivi_dati(radice)
        cls.prima = dati.DATI, dati.CACHE
        dati.DATI, dati.CACHE = str(radice), str(radice / 'cache')

    @classmethod
    def tearDownClass(cls):
        dati.DATI, dati.CACHE = cls.prima
        cls.tmp.cleanup()

    def meccanica(self, corpo, tf=(1,), **motore):
        req = {'tipo': 'meccanica', 'codice': TESTA + corpo, 'parametri': {}, 'dal': '2020-01-01', 'al': '2020-06-30',
               'nome': 'finta', 'motore': dict({'classe': 'S', 'simbolo': 'NQ', 'tf': list(tf), 'punto': 20.0,
                                                'comm_lato': 2.0, 'riscaldamento': 20, 'tick': 0.25}, **motore)}
        with tempfile.TemporaryDirectory() as d:
            return esecutore.esegui(req, Path(d))['metriche']

    def esito(self, corpo, atteso, **kw):
        m = self.meccanica(corpo, **kw)
        t = m['troncamento']
        self.assertEqual(t['esito'], atteso, t)
        self.assertLessEqual(set(t), CHIAVI)
        return m, t

    def fallisce(self, corpo, **kw):
        _, t = self.esito(corpo, 'fallisce', **kw)
        self.assertGreater(t['non_coincidono'], 0)
        self.assertRegex(t['prima_differenza'], r'^2020-\d\d-\d\d \d\d:\d\d$')

    def passa(self, corpo, **kw):
        _, t = self.esito(corpo, 'passa', **kw)
        self.assertEqual((t['tagli'], t['non_coincidono']), (troncamento.TAGLI, 0))

    def test_legge_la_barra_dopo(self):
        self.fallisce(BARRA_DOPO)

    def test_normalizza_su_tutta_la_serie(self):
        self.fallisce(NORMALIZZA)

    def test_legge_la_barra_oraria_prima_che_chiuda(self):
        self.fallisce(ORARIA_APERTA, tf=(1, 60))

    def test_cache_di_modulo(self):
        self.fallisce(CACHE_DI_MODULO)

    def test_legge_la_serie_in_piu_avanti(self):
        self.fallisce(SERIE_IN_PIU, extra=['x'])

    def test_ordine_non_eseguito_che_sa_del_futuro(self):
        self.fallisce(ORDINE_NON_ESEGUITO)

    def test_limite_ripetuto_deciso_guardando_la_barra_dopo(self):
        self.fallisce(LIMITE_BARA)

    def test_stop_ripetuto_deciso_guardando_la_barra_dopo(self):
        self.fallisce(STOP_BARA)

    def test_limite_short_ripetuto(self):
        self.fallisce(LIMITE_SHORT_BARA)

    def test_limite_che_si_sposta_a_ogni_barra(self):
        self.fallisce(LIMITE_MOBILE_BARA)

    def test_pulita_con_stop_ripetuto(self):
        self.passa(STOP_PULITO)

    def test_pulita_con_limite_ripetuto(self):
        self.passa(LIMITE_PULITO)

    def test_pulita_intraday_con_la_fine_seduta_dall_orario(self):
        self.passa(PULITA)

    def test_pulita_su_btc_con_commissione_in_percentuale(self):
        self.passa(PULITA, comm_lato=0.0, comm_pct=0.05)

    def test_pulita_con_posizione_aperta_al_taglio_notte_e_sessione(self):
        aperte, vero = [], troncamento._scegli

        def spia(barre, ordini, eseguiti, *a):
            tagli = vero(barre, ordini, eseguiti, *a)
            for t, _ in tagli:
                n = sum(1 if e[1] == 'ingresso' else -1 for e in eseguiti if e[0] <= t)
                aperte.append(n > 0)
            return tagli
        troncamento._scegli = spia
        try:
            self.passa(PULITA_NOTTE, tf=(1, 240), notte=True, sessione=True)
        finally:
            troncamento._scegli = vero
        self.assertTrue(any(aperte), 'nessun taglio con la posizione aperta')

    def test_pulita_che_conta_i_minuti_della_barra_lunga(self):
        self.passa(CONTA_MINUTI, tf=(1, 10))

    def test_pulita_con_gambe_parziali(self):
        self.passa(GAMBE, notte=True)

    def test_con_i_dati_tagliati_si_ferma_non_passa(self):
        _, t = self.esito(SI_FERMA, 'non verificabile')
        self.assertIn('IndexError', t['motivo'])

    def test_nessun_trade(self):
        _, t = self.esito(MAI, 'non verificabile')
        self.assertEqual(t['motivo'], 'nessun trade')

    def test_un_errore_del_test_non_diventa_passa(self):
        vero = troncamento._inventate
        troncamento._inventate = lambda *a: 1 / 0
        try:
            m, t = self.esito(PULITA, 'non verificabile')
        finally:
            troncamento._inventate = vero
        self.assertIn('ZeroDivisionError', t['motivo'])
        self.assertGreater(m['trade'], 0)                     # la meccanica resta

    def test_mai_un_taglio_nell_ora_ripetuta(self):
        # al ritorno dell'ora solare (BTCUSDT) l'orologio torna indietro: li' «fino a T» non e' un prefisso delle barre
        base = dt.datetime(2020, 1, 1)
        ore = list(range(0, 300)) + list(range(240, 700))          # sessanta ore ripetute
        barre = [dati.Barra(base + dt.timedelta(hours=h), 1, 1, 1, 1, 1, [(1, 1, 1, 1)]) for h in ore]
        ordini = [(b.t, 'ordine', 'X', 'mercato', 1, 1, None, False, None, False) for b in barre]
        tempi = [b.t for b in barre]
        for seme in range(30):
            for t, _ in troncamento._scegli(barre, ordini, [], base, troncamento.TAGLI, seme):
                prima = [x <= t for x in tempi]
                self.assertEqual(prima, sorted(prima, reverse=True), t)

    def test_stessi_tagli_a_ogni_giro_e_stessa_meccanica(self):
        a, b = self.meccanica(BARRA_DOPO), self.meccanica(BARRA_DOPO)
        self.assertEqual(a, b)

    def test_nell_esito_niente_prezzi(self):
        for corpo in (BARRA_DOPO, ORDINE_NON_ESEGUITO, PULITA):
            t = self.meccanica(corpo)['troncamento']
            testo = json.dumps(t) + troncamento.riga(t)
            self.assertNotRegex(testo, r'(?<![\d-])[23]\d{3}\.\d|\$')

    def test_riga_uguale_nel_client_e_run_vecchie(self):
        from lab import cliente
        for t in (None, {'esito': 'passa', 'tagli': 8, 'date_tagli': ['2020-01-02'], 'non_coincidono': 0},
                  {'esito': 'fallisce', 'tagli': 8, 'date_tagli': [], 'non_coincidono': 3,
                   'prima_differenza': '2020-01-02 10:00', 'motivo': 'x'}):
            self.assertEqual(cliente._troncamento_testo(t), troncamento.riga(t))
        self.assertEqual(troncamento.riga(None), 'troncamento non fatto')
        vecchia = {'id': 1, 'tipo': 'meccanica', 'slug': 'x', 'stato': 'fatta', 'metriche': {'trade': 3}}
        self.assertIn('troncamento non fatto', cliente._run_testo(vecchia))


if __name__ == '__main__':
    unittest.main()
