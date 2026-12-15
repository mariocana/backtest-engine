"""Barre da datalake (trading-lab/datalake) in sola lettura.

Il file e' l'export di MultiCharts a 1 minuto (`<SIMBOLO>_1min.csv`, piu' `<SIMBOLO>_recent.csv`): ora di Chicago, `time` = ora di
CHIUSURA della barra (HHMM), sessione 17:00-16:00 senza pause, continuous back-adjusted di
TradeStation. Le barre piu' lunghe si costruiscono come le costruisce MultiCharts: etichetta = ora
di chiusura, confini allineati all'orologio (1701-1705 -> barra delle 17:05). Con `sessione=True` i
confini partono invece dall'apertura della sessione presa dai dati (la prima barra dopo una pausa di
piu' di 30 minuti, arrotondata all'ora intera), come MultiCharts costruisce le barre dalla sessione: a 4 ore 17-21, 21-01, ...,
13-16, con l'ultima barra tagliata alla chiusura. Ogni barra tiene le sue barre da 1 minuto per il Bar
Magnifier. Uptick e downtick (colonne `upticks`, `downticks` dell'export, 15/12/2026) diventano `su` e `giu` della
barra, sommati sui minuti come UpTicks e DownTicks di EasyLanguage; None se il file non li ha.

Percorso dei dati: variabile DATALAKE_DATA, default `datalake/data` di questo stesso repository.
Cache delle barre lette in backtest-engine/.cache (ignorata da git): si rifa' quando il CSV cambia.
"""
import csv, os, pickle, datetime as dt

DATI = os.environ.get('DATALAKE_DATA', os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'datalake', 'data'))
CACHE = os.path.join(os.path.dirname(os.path.abspath(__file__)), '.cache')


class Barra:
    __slots__ = ('t', 'o', 'h', 'l', 'c', 'v', 'sub', 'ini', 'su', 'giu')

    def __init__(self, t, o, h, l, c, v, sub, ini=None, su=None, giu=None):
        self.t, self.o, self.h, self.l, self.c, self.v, self.sub = t, o, h, l, c, v, sub
        self.ini = t if ini is None else ini       # chiusura del primo minuto: la pausa prima della barra
        self.su, self.giu = su, giu                # UpTicks, DownTicks (None se l'export non li ha)

    @property
    def data(self):
        return self.t.date()

    @property
    def ora(self):                          # HHMM come Time di EasyLanguage
        return self.t.hour * 100 + self.t.minute

    def __repr__(self):
        return 'Barra(%s o=%.2f h=%.2f l=%.2f c=%.2f v=%d)' % (self.t, self.o, self.h, self.l, self.c, self.v)


def file_1min(simbolo):
    return os.path.join(DATI, 'multicharts', '%s_1min.csv' % simbolo)


def file_recente(simbolo):
    return os.path.join(DATI, 'multicharts', '%s_recent.csv' % simbolo)


def _leggi(p, d0, d1):
    out = []
    with open(p, newline='') as f:
        r = csv.reader(f)
        testa = next(r)
        iu = testa.index('upticks') if 'upticks' in testa else None
        idn = testa.index('downticks') if 'downticks' in testa else None
        for riga in r:
            d = int(riga[0])
            if d < d0 or d > d1:
                continue
            hm = int(riga[1])
            t = dt.datetime(d // 10000, d // 100 % 100, d % 100, hm // 100, hm % 100)
            v = riga[6]                      # intero negli export di MC, decimale nei perp crypto (BTC)
            out.append((t, float(riga[2]), float(riga[3]), float(riga[4]), float(riga[5]), int(v) if v.isdigit() else float(v),
                        int(riga[iu]) if iu is not None else None, int(riga[idn]) if idn is not None else None))
    return out


def minuti(simbolo, dal, al):
    """Barre da 1 minuto fra dal e al (date, inclusi): (datetime chiusura, o, h, l, c, volume, upticks, downticks).

    Storico `<SIMBOLO>_1min.csv` piu' il recente `<SIMBOLO>_recent.csv` (workspace sempre aperto,
    ultimi giorni): dove si sovrappongono vince il recente. Se sulla sovrapposizione i prezzi non
    coincidono c'e' stato un rollover dopo lo storico (il continuous e' riaggiustato all'indietro):
    si ferma, va riesportato lo storico."""
    p = file_1min(simbolo)
    if not os.path.exists(p):
        raise SystemExit('mancano i dati: %s (DATALAKE_DATA=%s)' % (p, DATI))
    d0, d1 = int(dal.strftime('%Y%m%d')), int(al.strftime('%Y%m%d'))
    out = _leggi(p, d0, d1)
    pr = file_recente(simbolo)
    if not os.path.exists(pr):
        return out
    rec = _leggi(pr, d0, d1)
    if not rec:
        return out
    vecchi = {r[0]: r for r in out if r[0] >= rec[0][0]}
    diversi = [r for r in rec if r[0] in vecchi and abs(vecchi[r[0]][4] - r[4]) > 1e-6]
    if len(diversi) > 0.05 * max(1, sum(1 for r in rec if r[0] in vecchi)):
        raise SystemExit('%s: %d barre del recente con un prezzo diverso dallo storico (es. %s): '
                         'rollover dopo l\'export dello storico, riesporta %s_1min.csv'
                         % (simbolo, len(diversi), diversi[0][0], simbolo))
    prima = [r for r in out if r[0] < rec[0][0]]
    if prima and rec[0][0] - prima[-1][0] > dt.timedelta(days=4):
        raise SystemExit('%s: buco fra lo storico (fino al %s) e il recente (dal %s): riesporta %s_1min.csv'
                         % (simbolo, prima[-1][0].date(), rec[0][0].date(), simbolo))
    return prima + rec


PAUSA = dt.timedelta(minutes=30)             # come la pausa di sessione del motore


def aggrega(mins, tf, sessione=False):
    """Barre da tf minuti con etichetta all'ora di chiusura e le barre da 1 minuto dentro.

    sessione=False: confini allineati all'orologio. sessione=True: confini contati dall'apertura della
    sessione, cioe' dalla prima barra dopo una pausa di piu' di PAUSA arrotondata all'ora intera
    (indipendente da `ore` e dagli orari della borsa); l'ultima barra di una sessione chiusa prende l'etichetta del suo ultimo minuto. La prima
    sessione dei dati, se comincia a meta' (dal = mezzanotte), si conta dal primo minuto letto: cade nel
    riscaldamento."""
    out, cur, chiave = [], None, None
    apertura = prec = None
    passo = dt.timedelta(minutes=tf)
    for t, o, h, l, c, v, *ticks in mins:
        su, giu = (ticks + [None, None])[:2]
        nuova = sessione and (prec is None or t - prec > PAUSA)
        if sessione:
            if nuova:                                # dall'ora intera: un primo minuto alle 17:03 conta dalle 17:00
                apertura = (t - dt.timedelta(minutes=1)).replace(minute=0, second=0, microsecond=0)
            n = (int((t - apertura).total_seconds()) // 60 - 1) // tf
            k = apertura + (n + 1) * passo
        else:
            m = t.hour * 60 + t.minute
            r = m % tf
            k = t + dt.timedelta(minutes=tf - r) if r else t
        if k != chiave or nuova:
            if cur:
                if nuova and cur.t > prec:              # ultima barra della sessione, tagliata
                    cur.t = prec
                out.append(cur)
            cur = Barra(k, o, h, l, c, v, [(o, h, l, c)], t, su, giu)
            chiave = k
        else:
            cur.h = max(cur.h, h)
            cur.l = min(cur.l, l)
            cur.c = c
            cur.v += v
            if cur.su is not None and su is not None:
                cur.su += su
                cur.giu += giu
            else:
                cur.su = cur.giu = None
            cur.sub.append((o, h, l, c))
        prec = t
    if cur:                                      # l'ultima dei dati puo' essere a meta': resta all'ora piena
        out.append(cur)
    return out


def barre(simbolo, tf, dal, al, ore=0, sessione=False):
    """Barre da tf minuti, con cache. dal/al: date. ore: sposta l'orologio dei dati (es. 1 =
    Chicago -> New York, per i report MC fatti con Time Zone Exchange su COMEX). sessione: confini
    dall'apertura della sessione invece che dall'orologio (vedi aggrega)."""
    firma = []
    for p in (file_1min(simbolo), file_recente(simbolo)):
        if os.path.exists(p):
            st = os.stat(p)
            firma.append('%d_%d' % (int(st.st_mtime), st.st_size))
    nome = 'b3_%s_%d_%s_%s_%s%s%s.pkl' % (simbolo, tf, dal, al, '_'.join(firma), '_h%d' % ore if ore else '',
                                       '_s' if sessione else '')
    cp = os.path.join(CACHE, nome)
    if os.path.exists(cp):
        with open(cp, 'rb') as f:
            return pickle.load(f)
    mins = minuti(simbolo, dal, al)
    if ore:
        d = dt.timedelta(hours=ore)
        mins = [(r[0] + d,) + r[1:] for r in mins]
    b = aggrega(mins, tf, sessione)
    os.makedirs(CACHE, exist_ok=True)
    with open(cp, 'wb') as f:
        pickle.dump(b, f, protocol=pickle.HIGHEST_PROTOCOL)
    return b


def extra(simbolo, nome):
    """Serie in piu' accanto alle barre: <SIMBOLO>_<nome>.csv con colonne date, time (come le barre: Chicago,
    chiusura) e poi numeri. Ritorna {datetime di chiusura: {colonna: valore}}. La strategia che la usa la
    dichiara nel registro (extra=('<nome>',)), la riceve nel costruttore come extra={nome: serie} e legge solo i minuti
    fino a quello della barra corrente."""
    p = os.path.join(DATI, 'multicharts', '%s_%s.csv' % (simbolo, nome))
    if not os.path.exists(p):
        raise SystemExit('mancano i dati: %s (DATALAKE_DATA=%s)' % (p, DATI))
    out = {}
    with open(p, newline='') as f:
        r = csv.reader(f)
        colonne = next(r)[2:]
        for riga in r:
            d, hm = int(riga[0]), int(riga[1])
            t = dt.datetime(d // 10000, d // 100 % 100, d % 100, hm // 100, hm % 100)
            out[t] = {c: float(v) for c, v in zip(colonne, riga[2:])}
    return out


def argomenti_extra(st):
    """Gli argomenti in piu' per il costruttore della strategia: {} oppure {'extra': {nome: serie}}. La strategia non
    legge file (il controllo del Lab non le lascia importare dati): la serie gliela passa chi la costruisce."""
    nomi = st.get('extra') or ()
    return {'extra': {n: extra(st['simbolo'], n) for n in nomi}} if nomi else {}


def ultimo_giorno(simbolo):
    ultimo = None
    for p in (file_1min(simbolo), file_recente(simbolo)):
        if not os.path.exists(p) or os.path.getsize(p) < 200:
            continue
        with open(p, 'rb') as f:
            f.seek(-200, 2)
            d = int(f.read().decode().strip().splitlines()[-1].split(',')[0])
        g = dt.date(d // 10000, d // 100 % 100, d % 100)
        ultimo = max(ultimo, g) if ultimo else g
    return ultimo
