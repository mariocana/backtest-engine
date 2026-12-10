"""Il genoma del Paperlab (fase 8 del piano del live, 10/12/2026): una strategia del motore fatta di pezzi delle
strategie che hanno il Python nel motore (decisione e del 09/12/2026). Il Lab lo carica come testo (lab/esecutore.py,
tipo "paperlab"): niente import del Lab qui dentro.

I pezzi e da dove vengono:
- ingressi: `or_breakout` (OBO: chiusura oltre il range d'apertura), `noise_break` (VB8: chiusura oltre l'apertura
  del giorno ± k x ATR giornaliero), `range_stop` (Gold Asian Range: stop sugli estremi del range notturno),
  `vwap_pullback` (DPB: drift e VWAP in salita, poi la prima barra contro);
- filtri: `FiltroBias` (OBO: dove apre il giorno nel range notturno), `FiltroADX` (OBO), `FiltroVWAP` (VB8: dal lato
  giusto del VWAP), `FiltroBarra` (OBO: niente ingressi su una barra troppo lunga);
- stop: `atr` (OBO: k x ATR giornaliero) o `range` (Gold: k x il range di riferimento dell'ingresso); target: R
  multipli dello stop (OBO), o nessuno (Gold);
- uscite: `UscitaVWAP` (VB8: n chiusure di fila dal lato sbagliato del VWAP) e l'uscita a tempo (tutti).

Tutto è relativo (ATR, range, %, R), così lo stesso genoma ha senso su NQ, ES, GC e CL. L'ATR giornaliero e il range
notturno usano solo dati già chiusi. Orari di Chicago (come i dati); RTHOpen e RTHClose li mette il Paperlab per
mercato. Un trade alla volta, chiuso entro la giornata.
"""

DEFAULT = dict(RTHOpen=830, RTHClose=1500, Tick=0.25,
               Ingresso="or_breakout", ORMin=30, NoiseK=0.3, DriftBars=4, DriftPct=0.10, PullbackBars=6,
               Verso=0, FiltroBias=0, BiasLong=0.67, BiasShort=0.33, FiltroADX=0, ADXMin=20, ADXLen=14,
               FiltroVWAP=0, FiltroBarra=0, BarraMult=2.5, BarraLen=20,
               Stop="atr", StopK=0.3, TargetRR=2.0, UscitaVWAP=0,
               InizioMin=0, FineMin=210, FlatMin=30, MaxTrade=2, ATRGiorni=15)

INGRESSI = ("or_breakout", "noise_break", "range_stop", "vwap_pullback")


def _min(hhmm):
    return hhmm // 100 * 60 + hhmm % 100


class ADX:
    """ADX(len) di Wilder, come in strategie/obo.py."""

    def __init__(self, n):
        self.n, self.k, self.prev = n, 0, None
        self.tr = self.pdm = self.mdm = self.adx = 0.0
        self.dx_buf = []

    def aggiorna(self, h, l, c):
        if self.prev is None:
            self.prev = (h, l, c)
            return 0.0
        ph, pl, pc = self.prev
        self.prev = (h, l, c)
        su, giu = h - ph, pl - l
        pdm = su if su > giu and su > 0 else 0.0
        mdm = giu if giu > su and giu > 0 else 0.0
        tr = max(h, pc) - min(l, pc)
        n = self.n
        self.k += 1
        if self.k <= n:
            self.tr += tr / n; self.pdm += pdm / n; self.mdm += mdm / n
        else:
            self.tr += (tr - self.tr) / n
            self.pdm += (pdm - self.pdm) / n
            self.mdm += (mdm - self.mdm) / n
        if self.k < n or self.tr <= 0:
            return self.adx
        dip, dim = 100 * self.pdm / self.tr, 100 * self.mdm / self.tr
        dx = 100 * abs(dip - dim) / (dip + dim) if dip + dim > 0 else 0.0
        if len(self.dx_buf) < n:
            self.dx_buf.append(dx)
            self.adx = sum(self.dx_buf) / len(self.dx_buf)
        else:
            self.adx += (dx - self.adx) / n
        return self.adx


class Genoma:
    def __init__(self, **inp):
        self.p = dict(DEFAULT, **inp)
        if self.p["Ingresso"] not in INGRESSI or self.p["Stop"] not in ("atr", "range"):
            raise ValueError(f"genoma non valido: {self.p['Ingresso']!r} / {self.p['Stop']!r}")
        self.adx = ADX(self.p["ADXLen"])
        self.rng, self.chiusure = [], []
        self.trs, self.atr = [], 0.0
        self.prevCl = None
        self.dataPrec = None
        self._giorno()

    def _giorno(self):
        self.rthHi, self.rthLo, self.rthCl, self.rthVisto = 0.0, 1e18, 0.0, False
        self.onHi, self.onLo = 0.0, 1e18
        self.apertura = 0.0
        self.orHi, self.orLo, self.orFatto = 0.0, 1e18, False
        self.pv = self.vol = 0.0
        self.vwap = self.vwapPrec = 0.0
        self.armato, self.barreArmato = 0, 0
        self.ingressi, self.contro = 0, 0
        self.mpPrec, self.stopMesso = 0, False

    def su_barra(self, ctx):
        p, b = self.p, ctx.b()
        apre, chiude = _min(p["RTHOpen"]), _min(p["RTHClose"])
        m = _min(b.ora)
        adx = self.adx.aggiorna(b.h, b.l, b.c)
        n = p["BarraLen"]
        media = sum(self.rng[-n:]) / n if len(self.rng) >= n else 0.0
        self.rng.append(b.h - b.l)
        self.chiusure.append(b.c)
        if len(self.rng) > 400:
            del self.rng[:200]
            del self.chiusure[:200]

        if self.dataPrec is not None and b.data != self.dataPrec:      # giorno nuovo: l'ATR dal giorno chiuso
            if self.rthVisto:
                tr = self.rthHi - self.rthLo
                if self.prevCl is not None:
                    tr = max(tr, abs(self.rthHi - self.prevCl), abs(self.rthLo - self.prevCl))
                self.trs = (self.trs + [tr])[-p["ATRGiorni"]:]
                self.prevCl = self.rthCl
                self.atr = sum(self.trs) / len(self.trs) if len(self.trs) >= p["ATRGiorni"] else 0.0
            self._giorno()
        self.dataPrec = b.data

        rth = apre < m <= chiude
        if not rth and m <= apre:                         # la notte del giorno, fino all'apertura
            self.onHi, self.onLo = max(self.onHi, b.h), min(self.onLo, b.l)
        if rth:
            if not self.rthVisto:
                self.rthHi, self.rthLo, self.rthVisto, self.apertura = b.h, b.l, True, b.o
            self.rthHi, self.rthLo, self.rthCl = max(self.rthHi, b.h), min(self.rthLo, b.l), b.c
            if b.v > 0:
                self.pv += (b.h + b.l + b.c) / 3 * b.v
                self.vol += b.v
            self.vwapPrec = self.vwap
            if self.vol > 0:
                self.vwap = self.pv / self.vol
            if m - apre <= p["ORMin"]:
                self.orHi, self.orLo = max(self.orHi, b.h), min(self.orLo, b.l)
            elif self.orHi > 0:
                self.orFatto = True

        mp = ctx.market_position
        if mp != 0 and self.mpPrec == 0:
            self.ingressi += 1
        self.mpPrec = mp
        dopo = m - apre if rth else -1
        flat = rth and dopo >= (chiude - apre) - p["FlatMin"]

        # --- uscite ---
        if mp != 0:
            if self.vwap > 0 and ((mp == 1 and b.c < self.vwap) or (mp == -1 and b.c > self.vwap)):
                self.contro += 1
            else:
                self.contro = 0
            uscita = flat or not rth or (p["UscitaVWAP"] > 0 and self.contro >= p["UscitaVWAP"])
            if uscita:
                if mp == 1:
                    ctx.sell("PL-XL")
                else:
                    ctx.buy_to_cover("PL-XS")
            return
        self.contro = 0
        ctx.set_stop_loss(None)                           # flat: stop e target li rimette l'ingresso
        ctx.set_profit_target(None)

        # --- ingressi ---
        finestra = rth and not flat and p["InizioMin"] < dopo <= p["FineMin"] and self.ingressi < p["MaxTrade"] \
            and self.atr > 0 and self.vwap > 0
        if not finestra:
            self.armato = 0
            return
        lato, ref = self._segnale(b, p)
        if p["Ingresso"] == "range_stop":
            self._range_stop(ctx, b, p, adx, media)
            return
        if lato == 0 or not self._filtri(lato, b, p, adx, media):
            return
        self._entra(ctx, lato, ref, p, None)

    def _segnale(self, b, p):
        """(lato, range di riferimento) dell'ingresso a mercato sulla barra dopo."""
        lato, ref = 0, self.atr
        if p["Ingresso"] == "or_breakout":
            if self.orFatto and self.orHi > self.orLo:
                ref = self.orHi - self.orLo
                lato = 1 if b.c > self.orHi else -1 if b.c < self.orLo else 0
        elif p["Ingresso"] == "noise_break":
            soglia = p["NoiseK"] * self.atr
            lato = 1 if b.c > self.apertura + soglia else -1 if b.c < self.apertura - soglia else 0
        elif p["Ingresso"] == "vwap_pullback":
            k = p["DriftBars"]
            if len(self.chiusure) > k and self.chiusure[-1 - k] > 0:
                drift = (b.c - self.chiusure[-1 - k]) / self.chiusure[-1 - k] * 100
                if b.c > self.vwap > self.vwapPrec and drift >= p["DriftPct"]:
                    self.armato, self.barreArmato = 1, 0
                elif b.c < self.vwap < self.vwapPrec and drift <= -p["DriftPct"]:
                    self.armato, self.barreArmato = -1, 0
                elif self.armato:
                    self.barreArmato += 1
                    if self.barreArmato > p["PullbackBars"]:
                        self.armato = 0
            if self.armato == 1 and b.c < b.o:
                lato = 1
            elif self.armato == -1 and b.c > b.o:
                lato = -1
            if lato:
                self.armato = 0
        if p["Verso"] and lato != p["Verso"]:
            lato = 0
        return lato, ref

    def _filtri(self, lato, b, p, adx, media):
        if p["FiltroBias"]:
            if not (self.onHi > self.onLo):
                return False
            pos = (self.apertura - self.onLo) / (self.onHi - self.onLo)
            if (lato == 1 and pos < p["BiasLong"]) or (lato == -1 and pos > p["BiasShort"]):
                return False
        if p["FiltroADX"] and adx < p["ADXMin"]:
            return False
        if p["FiltroVWAP"] and ((lato == 1 and b.c <= self.vwap) or (lato == -1 and b.c >= self.vwap)):
            return False
        if p["FiltroBarra"] and media > 0 and (b.h - b.l) > p["BarraMult"] * media:
            return False
        return True

    def _distanze(self, ref, p):
        stop = p["StopK"] * (ref if p["Stop"] == "range" and ref > 0 else self.atr)
        stop = max(stop, 4 * p["Tick"])
        return stop, (p["TargetRR"] * stop if p["TargetRR"] > 0 else None)

    def _entra(self, ctx, lato, ref, p, prezzo):
        stop, target = self._distanze(ref, p)
        ctx.set_stop_loss(stop)
        ctx.set_profit_target(target)
        tipo = "stop" if prezzo is not None else "mercato"
        if lato == 1:
            ctx.buy("PL-L", 1, prezzo, tipo)
        else:
            ctx.sell_short("PL-S", 1, prezzo, tipo)

    def _range_stop(self, ctx, b, p, adx, media):
        """Gli stop sugli estremi del range notturno, finché la finestra è aperta e non è entrato."""
        if not (self.onHi > self.onLo):
            return
        ref = self.onHi - self.onLo
        lunghi = p["Verso"] in (0, 1) and b.c < self.onHi and self._filtri(1, b, p, adx, media)
        corti = p["Verso"] in (0, -1) and b.c > self.onLo and self._filtri(-1, b, p, adx, media)
        stop, target = self._distanze(ref, p)
        if lunghi or corti:
            ctx.set_stop_loss(stop)
            ctx.set_profit_target(target)
        if lunghi:
            ctx.buy("PL-L", 1, self.onHi, "stop")
        if corti:
            ctx.sell_short("PL-S", 1, self.onLo, "stop")
