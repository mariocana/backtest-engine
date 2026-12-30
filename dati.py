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

Cache in backtest-engine/.cache (ignorata da git): solo le barre da 1 minuto dello storico `<SIMBOLO>_1min.csv`, un file
per anno, buone per ogni tf, dal, al, ore e sessione. Il recente si rilegge sempre e le barre si rifanno da capo, cosi' un
CSV recente nuovo non riscrive niente. La cache ha un tetto (DATI_CACHE_MAX_GB, default 10): dopo ogni scrittura
si tolgono i file di un CSV cambiato e, oltre il tetto, quelli usati da piu' tempo. Non puo' far fallire una run: un file
sparito o rovinato si rifa', una scrittura che non riesce (disco pieno) si salta.
"""
import csv, gc, hashlib, os, pickle, re, sys, time, uuid, datetime as dt

DATI = os.environ.get('DATALAKE_DATA', os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'datalake', 'data'))
CACHE = os.path.join(os.path.dirname(os.path.abspath(__file__)), '.cache')
# 10 GB: i blocchi dei cinque mercati dal 2019 sono circa 1,25 GB; il resto e' margine (mercati e anni in piu', copie dei
# test) e il disco di Docker (175 GB) non si riempie. Ogni macchina ha la sua cache, quindi il suo tetto.
CACHE_MAX_GB = 10.0
# i nomi che la pulizia puo' toccare: solo file di questo modulo, al primo livello di CACHE (mai lab-dati)
BLOCCO = re.compile(r'm4_(?P<simbolo>.+)_(?P<dati>[0-9a-f]{8})_(?P<mtime>\d+)_(?P<size>\d+)_(?P<anno>\d{4})\.pkl')
VECCHIO = re.compile(r'(b[23]_)?.+_\d+_\d{4}-\d\d-\d\d_\d{4}-\d\d-\d\d_.*\.pkl')     # barre intere, prima del 30/12/2026
PARZIALE = re.compile(r'm4_.+\.parziale')
PARZIALE_MORTO_S = 3600                      # un processo ucciso a meta' scrittura lascia il suo file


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


def _righe(p, d0, d1):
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
            yield (t, float(riga[2]), float(riga[3]), float(riga[4]), float(riga[5]), int(v) if v.isdigit() else float(v),
                   int(riga[iu]) if iu is not None else None, int(riga[idn]) if idn is not None else None)


def _leggi(p, d0, d1):
    return list(_righe(p, d0, d1))


def _firma(p):
    st = os.stat(p)
    return st.st_mtime_ns, st.st_size


def _impronta_dati():
    """Distingue le cartelle dei dati: i CSV finti dei test non toccano i blocchi di quelli veri."""
    return hashlib.sha1(os.path.abspath(DATI).encode()).hexdigest()[:8]


def _carica(cp):
    """Il blocco in cache, o None se non c'e' o e' rovinato. La lettura aggiorna la data: e' l'ultimo uso."""
    try:
        with open(cp, 'rb') as f:
            righe = pickle.load(f)
    except MemoryError:
        raise
    except Exception:                        # noqa: BLE001 - un pickle rovinato solleva di tutto: si rifa'
        return None
    if not isinstance(righe, list):
        return None
    try:
        os.utime(cp)
    except OSError:
        pass
    return righe


def _salva(cp, righe):
    """File temporaneo e rinomina: chi legge vede il blocco intero o niente. False se non si riesce a scrivere."""
    tmp = '%s.%d.%s.parziale' % (cp, os.getpid(), uuid.uuid4().hex[:8])
    try:
        os.makedirs(os.path.dirname(cp), exist_ok=True)
        with open(tmp, 'wb') as f:
            pickle.dump(righe, f, protocol=pickle.HIGHEST_PROTOCOL)
        os.replace(tmp, cp)
        return True
    except OSError:
        return False
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def _superato(m, attuali):
    """True se il blocco e' di una versione del CSV che non c'e' piu'. Il CSV si guarda adesso, non quando il processo
    e' partito; di un'altra cartella dei dati non si sa, e decide il tetto."""
    if m['dati'] != _impronta_dati():
        return False
    s = m['simbolo']
    if s not in attuali:
        try:
            attuali[s] = _firma(file_1min(s))
        except FileNotFoundError:
            attuali[s] = None
        except OSError:
            return False
    return attuali[s] != (int(m['mtime']), int(m['size']))


def pulisci():
    """Toglie dalla cache i blocchi superati, i pickle del vecchio formato e i parziali abbandonati, poi i file usati da
    piu' tempo finche' il totale sta nel tetto. Piu' processi insieme: un file gia' sparito si salta, e chi lo sta
    leggendo lo tiene aperto fino alla fine."""
    try:
        tetto = float(os.environ.get('DATI_CACHE_MAX_GB') or CACHE_MAX_GB) * 1e9
    except ValueError:
        tetto = CACHE_MAX_GB * 1e9
    def togli(p):
        try:
            os.unlink(p)
            return True
        except FileNotFoundError:
            return True
        except OSError:
            return False
    attuali, tenuti, totale, adesso = {}, [], 0, time.time()
    try:
        voci = list(os.scandir(CACHE))
    except OSError:
        return
    for e in voci:
        m = BLOCCO.fullmatch(e.name)
        parziale = PARZIALE.fullmatch(e.name)
        if not (m or parziale or VECCHIO.fullmatch(e.name)):
            continue
        try:
            if not e.is_file(follow_symlinks=False):
                continue
            st = e.stat(follow_symlinks=False)
        except OSError:
            continue
        if parziale:
            if adesso - st.st_mtime > PARZIALE_MORTO_S and togli(e.path):
                continue
        elif (m is None or _superato(m, attuali)) and togli(e.path):
            continue
        totale += st.st_size
        if not parziale:                     # un parziale recente e' di chi sta scrivendo: conta ma resta
            tenuti.append((st.st_mtime_ns, e.path, st.st_size))
    for _, p, size in sorted(tenuti):
        if totale <= tetto:
            break
        if togli(p):
            totale -= size


def _storico(simbolo, d0, d1):
    """Come _leggi sullo storico, passando dai blocchi per anno. Se ne manca uno si legge il CSV una volta sola e si
    salvano tutti gli anni che ha (e, vuoti, quelli chiesti che non ha)."""
    p = file_1min(simbolo)
    firma = _firma(p)
    base = os.path.join(CACHE, 'm4_%s_%s_%d_%d_' % ((simbolo, _impronta_dati()) + firma))
    anni = range(d0 // 10000, d1 // 10000 + 1)
    lo = dt.datetime(d0 // 10000, d0 // 100 % 100, d0 % 100)
    hi = dt.datetime(d1 // 10000, d1 // 100 % 100, d1 % 100) + dt.timedelta(days=1)
    out = []
    for anno in anni:
        righe = _carica(base + '%d.pkl' % anno)
        if righe is None:
            break
        out += righe if lo.year < anno < hi.year else [r for r in righe if lo <= r[0] < hi]
    else:
        return out

    out, blocco, visti, scritto, si_scrive = [], [], set(), False, True

    def chiudi(anno, righe):
        nonlocal scritto, si_scrive
        visti.add(anno)
        cp = base + '%d.pkl' % anno
        if not si_scrive or _carica(cp) is not None:
            return
        try:
            if _firma(p) != firma:           # il CSV e' cambiato mentre si leggeva: non si salva niente
                si_scrive = False
                return
        except OSError:
            si_scrive = False
            return
        si_scrive = _salva(cp, righe)
        scritto = scritto or si_scrive

    anno = None
    try:
        for r in _righe(p, 0, 99999999):
            if r[0].year != anno:
                if anno is not None:
                    if r[0].year < anno:     # anni non in ordine: niente blocchi
                        return _leggi(p, d0, d1)
                    chiudi(anno, blocco)
                anno, blocco = r[0].year, []
            blocco.append(r)
            if lo <= r[0] < hi:
                out.append(r)
    except (ValueError, IndexError):         # una riga rotta fuori dall'intervallo non ferma chi non la chiede
        return _leggi(p, d0, d1)
    if anno is not None:
        chiudi(anno, blocco)
    for a in anni:
        if a not in visti:
            chiudi(a, [])
    if scritto or not si_scrive:             # anche col disco pieno: i file superati liberano posto
        pulisci()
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
    out = _storico(simbolo, d0, d1)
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
    """Barre da tf minuti. dal/al: date. ore: sposta l'orologio dei dati (es. 1 = Chicago -> New York, per i report MC
    fatti con Time Zone Exchange su COMEX). sessione: confini dall'apertura della sessione invece che dall'orologio (vedi
    aggrega). In cache ci sono i minuti dello storico (vedi minuti), non le barre."""
    acceso = gc.isenabled()
    gc.disable()                        # milioni di oggetti nuovi e nessun ciclo: il GC li ripassava a vuoto
    try:
        mins = minuti(simbolo, dal, al)
        if ore:
            d = dt.timedelta(hours=ore)
            mins = [(r[0] + d,) + r[1:] for r in mins]
        return aggrega(mins, tf, sessione)
    finally:
        if acceso:
            gc.enable()


ETA_MAX = 'eta_max_giorni'          # colonna scritta da datalake (applications/serie_motore.py): non e' un dato


def file_extra(simbolo, nome):
    return os.path.join(DATI, 'multicharts', '%s_%s.csv' % (simbolo, nome))


def eta_max(p):
    """L'eta' massima dichiarata nel CSV di una serie (giorni), o None se il file non la porta (NQ_flip.csv)."""
    with open(p, newline='') as f:
        r = csv.reader(f)
        testa, riga = next(r), next(r, None)
    return int(riga[testa.index(ETA_MAX)]) if riga and ETA_MAX in testa else None


def extra(simbolo, nome):
    """Serie in piu' accanto alle barre: <SIMBOLO>_<nome>.csv con colonne date, time (come le barre: Chicago,
    chiusura) e poi numeri. Ritorna {datetime di chiusura: {colonna: valore}}. La strategia che la usa la
    dichiara nel registro (extra=('<nome>',)), la riceve nel costruttore come extra={nome: serie} e legge solo i minuti
    fino a quello della barra corrente."""
    p = file_extra(simbolo, nome)
    if not os.path.exists(p):
        raise SystemExit('mancano i dati: %s (DATALAKE_DATA=%s)' % (p, DATI))
    out = {}
    with open(p, newline='') as f:
        r = csv.reader(f)
        colonne = next(r)[2:]
        for riga in r:
            d, hm = int(riga[0]), int(riga[1])
            t = dt.datetime(d // 10000, d // 100 % 100, d % 100, hm // 100, hm % 100)
            out[t] = {c: float(v) for c, v in zip(colonne, riga[2:]) if c != ETA_MAX}
    return out


def argomenti_extra(st, al):
    """Gli argomenti in piu' per il costruttore della strategia: {} oppure {'extra': {nome: serie}}. La strategia non
    legge file (il controllo del Lab non le lascia importare dati): la serie gliela passa chi la costruisce.

    al: l'ultimo giorno del periodo chiesto. Se la serie finisce piu' di eta_max_giorni prima, la run si ferma: la
    strategia leggerebbe in silenzio un valore vecchio. Un file che continua dopo `al` passa, anche se ha buchi prima
    (i ritardi veri, come ION). Un file senza la colonna dell'eta' non si controlla, e lo si dice."""
    nomi = st.get('extra') or ()
    out = {}
    for n in nomi:
        serie = out[n] = extra(st['simbolo'], n)
        limite = eta_max(file_extra(st['simbolo'], n))
        nome = '%s_%s.csv' % (st['simbolo'], n)
        if limite is None:
            print('%s: nessuna eta\' massima dichiarata, eta\' del dato non controllata' % nome, file=sys.stderr)
            continue
        ultimo = max(serie).date()
        if (al - ultimo).days > limite:
            raise SystemExit('serie troppo vecchia: l\'ultimo dato di %s e\' del %s, il periodo chiesto finisce il %s '
                             '(massimo %d giorni). Aggiorna la sorgente dalla scheda Raccolta di datalake.'
                             % (nome, ultimo, al, limite))
    return {'extra': out} if nomi else {}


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
