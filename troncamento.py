"""Test di troncamento: scopre le strategie che guardano il futuro.

Si taglia lo storico alla chiusura di una barra T e si rifa' girare la strategia da capo. T si sceglie dove la
strategia decide: la prima barra di una serie di ordini ripetuti, non l'ultima prima dell'eseguito. Tutto quello che ha deciso
fino a T (ordini piazzati, anche non eseguiti, livelli di SetStopLoss / SetProfitTarget, ingressi, gambe e uscite) deve
essere identico a quello deciso con i dati completi: se cambia, il codice usa dati che a T non esistevano.

Cosa vede la strategia nella run tagliata, per ogni serie (barre, timeframe superiori, serie `extra`):
- fino a T: i dati veri;
- per i FINESTRA giorni dopo T: solo il calendario (l'ora delle barre e quanti minuti contengono), con prezzi e
  volumi inventati, molto sopra o molto sotto l'ultimo prezzo (dove c'e' una decisione, entrambi);
- oltre: niente.
Il calendario resta perche' molte strategie leggono l'ORA della barra dopo per sapere se la seduta finisce (l'orario
di borsa si sa in anticipo): senza, l'ultima barra prima del taglio darebbe falsi allarmi. I prezzi inventati fanno
saltare chi quella barra la legge davvero. Resta scoperto chi usa solo gli orari futuri entro la finestra.

La run tagliata si ferma alla barra dopo T: la chiusura forzata di fine dati non esiste e una barra di timeframe
superiore non ancora chiusa a T e' inventata come le altre.

Il motore non cambia: la strategia e' avvolta in un `Registro` che annota gli ordini dopo ogni `su_barra`.

L'esito (`verifica`) contiene solo: passa / fallisce / non verificabile, quanti tagli, le loro date, quante decisioni
non coincidono e giorno e ora della prima. Mai prezzi, punti, dollari, ne' il testo di un errore della strategia (puo'
contenere prezzi): e' la meccanica, e la leggono gli agenti.
"""
import bisect, datetime as dt, gc, itertools, random, time

from dati import Barra

TAGLI = 8
TAGLI_MINIMI = 4                          # sotto, per tempo, non si dice «passa»
SEME = 20261226
FINESTRA = dt.timedelta(days=10)
TEMPO_MAX_S = 600                         # per tutti i tagli; la run del Lab ha 1800 s in tutto
# quanti tagli per tipo di barra: dove la strategia decide, un'occhiata avanti di una barra si vede; altrove no.
# ingresso e uscita: la barra in cui si e' deciso l'ordine poi eseguito; ordine: di uno mai eseguito
QUOTE = (('ingresso', 3), ('uscita', 2), ('ordine', 1), ('posizione', 1), ('caso', 1))
DUE_VERSI = ('ingresso', 'uscita', 'ordine')     # tagli provati con i prezzi inventati sia sopra sia sotto


class _Taglio(BaseException):
    """La run tagliata e' arrivata oltre T. BaseException: un `except Exception` della strategia non la ferma."""


def _n(x):
    return 'nan' if x != x else x          # NaN != NaN darebbe un falso allarme


class Registro:
    """La strategia, con il diario di quello che decide. Il resto (attributi, `p`) passa alla strategia."""

    def __init__(self, strategia, fino=None):
        self._s, self._fino = strategia, fino
        self.ordini, self.ctx, self.guasto = [], None, None
        self._uguali = {}                  # stop e target si ripetono a ogni barra: un oggetto solo

    def __getattr__(self, nome):
        return getattr(self.__dict__['_s'], nome)

    def su_barra(self, ctx):
        self.ctx = ctx
        t = ctx.b().t
        if self._fino is not None and t > self._fino:
            raise _Taglio
        self._s.su_barra(ctx)
        try:
            for o in ctx.ordini:           # copia dei valori: il motore poi arrotonda o.prezzo sul posto
                v = None if o.prezzo is None else _n(o.prezzo)
                v = self._uguali.setdefault(v, v)
                self.ordini.append((t, 'ordine', o.nome, o.tipo, o.lato, _n(o.qta), v, o.uscita, o.da, o.ribil))
            if ctx.stop_pts is not None or ctx.target_pts is not None:
                self.ordini.append((t, 'livelli', '', ctx.stop_pts, ctx.target_pts))
        except Exception as e:             # noqa: BLE001 - il test non deve rompere la meccanica
            self.guasto = type(e).__name__


def _eseguiti(ctx):
    """Ingressi, gambe e uscite di tutti i trade, chiusi e aperti: (ora, cosa, nome, ...)."""
    if ctx is None:
        return []
    aperti = list(ctx._aperti.values()) if ctx.per_nome else [ctx.trade] if ctx.trade else []
    visti, out = set(), []
    for tr in list(ctx.chiusi) + aperti:
        if id(tr) in visti:
            continue
        visti.add(id(tr))
        for t, p, q, nome in tr.fills:
            out.append((t, 'ingresso', nome, tr.lato, _n(p), _n(q)))
        if tr.t_out is not None:
            out.append((tr.t_out, 'uscita', tr.nome_out, tr.lato, _n(tr.p_out), _n(tr.qta), tr.nome_in))
    out.sort(key=repr)
    out.sort(key=lambda e: e[0])
    return out


def _fino_a(eventi, tempi, t):
    return eventi[:bisect.bisect_right(tempi, t)]


def _diversi(pieno, tagliato):
    """Le decisioni (ora, cosa, nome) che non coincidono."""
    if pieno == tagliato:
        return set()
    a, b = {}, {}
    for d, eventi in ((a, pieno), (b, tagliato)):
        for e in eventi:
            d.setdefault(e[:3], []).append(repr(e[3:]))
    return {k for k in set(a) | set(b) if sorted(a.get(k, [])) != sorted(b.get(k, []))}


# ---------------------------------------------------------------- i dati tagliati

def _inventate(barre, t, su):
    """La serie tagliata a t: barre vere con etichetta <= t, poi solo il calendario di FINESTRA, con dati inventati."""
    k = bisect.bisect_right(barre, t, key=lambda b: b.t)
    out = barre[:k]
    fine = bisect.bisect_right(barre, t + FINESTRA, key=lambda b: b.t)
    if fine == k:
        return out
    ultimo = barre[k - 1] if k else None
    base = ultimo.c if ultimo else barre[k].o
    passo = abs(base) * 0.02 or 1.0
    centro = base + passo * (5 if su else -5)          # circa il 10% piu' in alto o piu' in basso
    for i, b in enumerate(barre[k:fine]):
        o = centro + passo * (i % 5) / 16
        c = o + passo / (8 if su else -8)
        h, l = max(o, c) + passo / 8, min(o, c) - passo / 8
        v = (ultimo.v if ultimo else 1) * 3 + 1 + i % 7
        tick = None if b.su is None else (v if su else 1), None if b.su is None else (1 if su else v)
        out.append(Barra(b.t, o, h, l, c, v, [(o, h, l, c)] * len(b.sub), b.ini, *tick))
    return out


def _extra_tagliate(extra, t, su):
    """Lo stesso per le serie in piu' ({'extra': {nome: {ora: {colonna: valore}}}})."""
    if not extra:
        return extra
    segno = 1 if su else -1
    out = {}
    for nome, serie in extra['extra'].items():
        out[nome] = {m: (v if m <= t else {c: segno * (abs(x) * 3 + 1000) for c, x in v.items()})
                     for m, v in serie.items() if m <= t + FINESTRA}
    return {'extra': out}


# ---------------------------------------------------------------- dove tagliare

def _serie_di_ordini(tempi, ordini, eseguiti):
    """Dove si decide. Una serie e' lo stesso ordine ripetuto a barre consecutive: «uguale» (anche stessi prezzo e
    quantita') o «per nome» (il prezzo puo' muoversi, come un trailing). La decisione sta nella sua PRIMA barra:
    sull'ultima ripetizione prima dell'eseguito la run tagliata avrebbe gia' visto la barra dopo la decisione.

    Ritorna (eseguiti, mai): per ogni eseguito che viene da un ordine, (cosa, inizio per nome, inizio uguale), e gli
    inizi delle serie mai eseguite. Sono indici di barra."""
    da_cercare = {}                        # barra dell'ordine -> [(eseguito, a chiusura?)]
    for n, e in enumerate(eseguiti):       # this bar on close: stessa barra; gli altri: la barra prima
        j = bisect.bisect_left(tempi, e[0])
        da_cercare.setdefault(j - 1, []).append((n, False))
        da_cercare.setdefault(j, []).append((n, True))
    trovati, mai = {}, set()
    prima, barra_prima = ({}, {}), None    # serie aperte: chiave -> [inizio, eseguita]

    def chiudi(serie, restano):
        mai.update(v[0] for k, v in serie.items() if k not in restano and not v[1])

    for t, gruppo in itertools.groupby(ordini, key=lambda o: o[0]):
        gruppo = [o for o in gruppo if o[1] == 'ordine']
        if not gruppo:
            continue
        i = bisect.bisect_left(tempi, t)
        continua = barra_prima == i - 1
        adesso = ({}, {})                  # uguali, per nome
        chiavi = [(o[2:], (o[2], o[3], o[4], o[7], o[8])) for o in gruppo]
        for coppia in chiavi:
            for tipo, k in enumerate(coppia):
                vecchia = prima[tipo].get(k) if continua else None
                adesso[tipo].setdefault(k, vecchia or [i, False])
        for tipo in (0, 1):
            chiudi(prima[tipo], adesso[tipo] if continua else ())
        for n, a_chiusura in da_cercare.get(i, ()):
            cosa, nome = eseguiti[n][1], eseguiti[n][2]
            for o, (uguale, per_nome) in zip(gruppo, chiavi):
                # o[7]: ordine d'uscita. Un'uscita puo' venire da un ingresso opposto (inversione)
                if o[2] == nome and (o[3] == 'chiusura') == a_chiusura and not (cosa == 'ingresso' and o[7]):
                    a, b = adesso[0][uguale], adesso[1][per_nome]
                    a[1] = b[1] = True
                    trovati[n] = (cosa, b[0], a[0])
        prima, barra_prima = adesso, i
    for tipo in (0, 1):
        chiudi(prima[tipo], ())
    return [trovati[n] for n in sorted(trovati)], mai


def _scegli(barre, ordini, eseguiti, dal, quanti, seme):
    """[(T, versi)]: barre di taglio scelte con seme fisso, distribuite nel periodo, e i versi dei prezzi inventati
    da provare su ognuna (False giu', True su)."""
    tempi = [b.t for b in barre]
    primo = bisect.bisect_left(tempi, dal)
    ultimo = bisect.bisect_right(tempi, tempi[-1] - FINESTRA) if tempi else 0     # dopo serve il calendario
    if ultimo - primo < 1:
        primo, ultimo = bisect.bisect_left(tempi, dal), len(tempi) - 1
    # al ritorno dell'ora solare (BTCUSDT) l'orologio dei dati torna indietro di un'ora: si taglia solo dove «fino a
    # T» e' davvero un prefisso delle barre (niente di piu' tardi prima, niente di uguale o piu' presto dopo)
    fino = list(itertools.accumulate(tempi, max))
    dopo = list(itertools.accumulate(reversed(tempi), min))[::-1] + [dt.datetime.max]
    valida = lambda i: primo <= i < ultimo and fino[i] <= tempi[i] < dopo[i + 1]

    decisioni, mai = _serie_di_ordini(tempi, ordini, eseguiti)
    cand = {k: set() for k, _ in QUOTE}
    for cosa, per_nome, uguale in decisioni:        # coppie: i due inizi (spesso la stessa barra)
        if valida(per_nome) and valida(uguale):
            cand[cosa].add((per_nome, uguale))
    cand['ordine'] = {(i, i) for i in mai if valida(i)}
    aperto = {}
    for e in eseguiti:                              # una barra a meta' di ogni posizione
        if e[1] == 'ingresso':
            aperto.setdefault(e[2], e[0])
        else:
            t_in = aperto.pop(e[6], None)
            if t_in is not None:
                i, j = bisect.bisect_left(tempi, t_in), bisect.bisect_left(tempi, e[0])
                if j > i and valida((i + j) // 2):
                    cand['posizione'].add(((i + j) // 2,) * 2)
    cand = {k: sorted(v) for k, v in cand.items()}
    cand['caso'] = [i for i in range(primo, ultimo) if valida(i)]

    rng = random.Random(seme)
    scelti = {}                                     # barra -> tipo, nell'ordine di scelta

    def pesca(tipo, k):
        """k barre da k fette uguali dei candidati: cosi' coprono il periodo."""
        lista = cand[tipo]
        if tipo != 'caso':                          # alternati l'inizio per nome e quello uguale
            lista = [c for c in lista if c[0] not in scelti or c[1] not in scelti]
        k = min(k, len(lista))
        for n in range(k):
            c = lista[rng.randrange(n * len(lista) // k, (n + 1) * len(lista) // k)]
            if tipo != 'caso':
                c = c[n % 2] if c[n % 2] not in scelti else c[1 - n % 2]
            scelti.setdefault(c, tipo)

    for tipo, quota in QUOTE:
        pesca(tipo, max(1, round(quota * quanti / sum(q for _, q in QUOTE))))
    if len(scelti) < quanti:
        pesca('caso', quanti - len(scelti))
    # dove c'e' una decisione i due versi: chi guarda avanti si tradisce solo in quello che gli cambia la scelta.
    # Altrove uno solo, alternato. L'ordine e' quello di QUOTE: se il tempo finisce restano le decisioni
    return [(tempi[i], (n % 2 == 1, n % 2 == 0) if tipo in DUE_VERSI else (n % 2 == 1,))
            for n, (i, tipo) in enumerate(list(scelti.items())[:quanti])]


# ---------------------------------------------------------------- il test

def _esito(esito, tagli=(), diversi=(), motivo=None):
    out = {'esito': esito, 'tagli': len(tagli), 'date_tagli': sorted(t.date().isoformat() for t in tagli),
           'non_coincidono': len(diversi)}
    if diversi:
        out['prima_differenza'] = min(k[0] for k in diversi).strftime('%Y-%m-%d %H:%M')
    if motivo:
        out['motivo'] = motivo
    return out


def verifica(pieno, n_trade, carica_serie, extra, monta, dal, quanti=TAGLI, seme=SEME, tempo_max=TEMPO_MAX_S):
    """pieno: il Registro della run con i dati completi, a run finita. carica_serie(): le serie, lette da capo.
    extra: gli argomenti in piu' del costruttore. monta(serie, extra, fino) -> (Motore, Registro) con la strategia
    ricaricata da capo (niente stato o cache della run completa). dal: datetime da cui la strategia opera.
    Un errore del test non e' mai «passa»."""
    try:
        if pieno.guasto:
            return _esito('non verificabile', motivo='errore del test (%s)' % pieno.guasto)
        if not n_trade:
            return _esito('non verificabile', motivo='nessun trade')
        eseguiti = _eseguiti(pieno.ctx)
        pieno.ctx = pieno._s = None        # le barre della run completa si liberano prima di ricaricarle
        serie = carica_serie()
        gc.freeze()                        # milioni di oggetti gia' pronti: il GC non li ripassa a ogni run tagliata
        ordini = [o for o in pieno.ordini if o[0] >= dal]     # nel riscaldamento il motore scarta gli ordini
        t_ord = [o[0] for o in ordini]
        t_ese = [e[0] for e in eseguiti]
        tagli = _scegli(serie[0], ordini, eseguiti, dal, quanti, seme)
    except BaseException as e:             # noqa: BLE001
        return _esito('non verificabile', motivo='errore del test (%s)' % type(e).__name__)

    inizio, fatti, diversi, errore = time.monotonic(), [], set(), None
    for t, versi in tagli:
        passato = time.monotonic() - inizio
        if fatti and passato * (len(fatti) + 1) / len(fatti) > tempo_max:
            break
        completo = True
        for su in versi:
            try:
                motore, reg = monta([_inventate(x, t, su) for x in serie], _extra_tagliate(extra, t, su), t)
                try:
                    motore.gira(dal)
                except _Taglio:
                    pass
                if reg.guasto:
                    errore, completo = 'errore del test (%s)' % reg.guasto, False
                    continue
                diversi |= _diversi(_fino_a(ordini, t_ord, t), [o for o in reg.ordini if dal <= o[0] <= t])
                diversi |= _diversi(_fino_a(eseguiti, t_ese, t), [e for e in _eseguiti(reg.ctx) if e[0] <= t])
            except BaseException as e:     # noqa: BLE001 - anche SystemExit della strategia
                errore, completo = 'con i dati tagliati la strategia si ferma (%s)' % type(e).__name__, False
        if completo:
            fatti.append(t)                # un taglio vale solo con tutti i suoi versi

    gc.unfreeze()
    if diversi:
        return _esito('fallisce', fatti, diversi)
    if errore:
        return _esito('non verificabile', fatti, motivo=errore)
    if len(fatti) < min(TAGLI_MINIMI, len(tagli)) or not fatti:
        return _esito('non verificabile', fatti, motivo='tempo: %d tagli su %d' % (len(fatti), len(tagli)))
    return _esito('passa', fatti)


def riga(t):
    """Il risultato in una riga, per la CLI e per il client del Lab."""
    if not t:
        return 'troncamento non fatto'
    s = 'troncamento: %s · %d tagli' % (t['esito'].upper(), t['tagli'])
    if t['date_tagli']:
        s += ' (%s)' % ', '.join(t['date_tagli'])
    s += ' · decisioni che non coincidono: %d' % t['non_coincidono']
    if t.get('prima_differenza'):
        s += ' · la prima il %s' % t['prima_differenza']
    if t.get('motivo'):
        s += ' · %s' % t['motivo']
    return s
