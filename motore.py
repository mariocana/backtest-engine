"""Backtest a barre con la semantica di MultiCharts (modalita' Classic, IOG spento, Bar Magnifier).

- La strategia gira alla CHIUSURA di ogni barra e mette ordini validi solo per la barra dopo, come
  in EasyLanguage: un ordine non ripetuto decade.
- `mercato`: eseguito all'apertura della barra dopo.
- `stop` / `limite`: cercati dentro la barra dopo sulle barre da 1 minuto. In ogni minuto il prezzo
  va open -> estremo piu' vicino all'open -> l'altro -> close (regola del Bar Magnifier di MC).
  Stop: al prezzo dello stop, o all'apertura del minuto se ci e' gia' oltre. Limite: al tocco, al
  prezzo del limite o migliore.
- Le uscite le mette la strategia dalla chiusura della barra d'ingresso in poi: nella barra in cui
  entra non c'e' ancora nessuno stop, esattamente come in MC.
- Eccezione, come in MC: SetStopLoss e SetProfitTarget (`ctx.set_stop_loss`, `ctx.set_profit_target`, in punti
  dal prezzo d'ingresso) sono attivi gia' sulla barra d'ingresso, da quando l'ingresso a mercato e' eseguito
  all'apertura. Restano finche' la strategia non li cambia. Solo per gli ingressi a mercato: un ingresso a stop
  o limite dentro la barra li prende dalla barra dopo.
- `chiusura` (15/12/2026): "this bar on close" di EasyLanguage. Eseguito subito, alla chiusura della barra in
  cui la strategia lo mette, al suo close e con la sua ora (come lo timbra MC). Le uscite messe nella stessa
  chiamata valgono dalla barra dopo, come SetStopLoss / SetProfitTarget.
- Prezzi di stop e limite arrotondati al tick nel verso prudente: buy stop e sell limit in su,
  sell stop e buy limit in giu' (verificato sui report di Overnight Bias).
- `esci_a_chiusura`: SetExitOnClose, flat alla chiusura dell'ultima barra della sessione. La sessione
  finisce quando dalla chiusura di una barra al primo minuto della successiva passano piu' di 30
  minuti: vale per ogni lunghezza di barra, anche 60 e 240 minuti all'orologio. Le strategie
  daily e swing lo spengono con `notte=True` nella loro riga di strategie/__init__.py.
- Scaling-in sullo stesso lato (18/12/2026), SPENTO di default. Una strategia lo accende con l'attributo di
  classe `max_contratti_lato = N` (o con `Motore(..., max_lato=N)`): un ordine d'ingresso nello stesso verso della
  posizione viene eseguito se i contratti totali restano <= N (altrimenti rifiutato, come sempre); con N = 1,
  il default, il comportamento e' quello di prima. Un ciclo di scaling-in e' UN solo Trade: `qta` e' il totale
  dei contratti, `p_in` il prezzo medio ponderato degli ingressi, `t_in` il primo ingresso, `fills` l'elenco
  (t, prezzo, qta, nome) di ogni gamba; le uscite chiudono tutta la posizione. Commissioni e dollari restano
  esatti (sono lineari nei contratti). In questa modalita' quando una uscita chiude la posizione, gli ordini
  d'ingresso ancora pendenti dello stesso verso sono cancellati anche dentro la stessa barra (OCO di ciclo).
  `ctx.contratti` e' il numero di contratti aperti senza il moltiplicatore `molt` (x10).
- Posizioni per nome d'ingresso (18/12/2026), SPENTE di default: l'attributo di classe `posizioni_per_nome = True`
  (o `Motore(..., per_nome=True)`) e' la semantica di `From Entry` di MultiCharts. Piu' sotto-posizioni dello stesso
  verso restano aperte insieme, ognuna col suo nome d'ingresso: `buy('DC5', q)` apre la sotto-posizione 'DC5' (se 'DC5'
  e' gia' aperta l'ordine e' ignorato, come "niente piramidi" ma per nome; nomi diversi si sommano, senza limite di
  contratti). `sell('XDC5', da='DC5')` e `buy_to_cover(..., da=...)` chiudono SOLO la sotto-posizione 'DC5' (se non e'
  aperta, o e' dell'altro verso, l'ordine non fa niente); senza `da` chiudono tutte le sotto-posizioni del verso opposto,
  una per una. Ogni coppia ingresso/uscita e' UN Trade (qta, p_in, nome_in, nome_out suoi), quindi piu' trade si
  sovrappongono nel tempo. Un ingresso di verso opposto alle sotto-posizioni aperte le chiude tutte prima (inversione,
  come sempre). Escursioni (su/giu) per ogni sotto-posizione aperta; EOD e FINE chiudono tutte, ognuna col suo nome
  d'ingresso. `ctx.aperti` e' il dizionario {nome d'ingresso: Trade} delle sotto-posizioni aperte (anche nel modo di
  default: al piu' un elemento); `ctx.pos` e' la somma con segno delle quantita'. `Motore.gira()` ritorna i trade in
  ordine d'ingresso (a pari ingresso, in ordine d'uscita). Non si combina con lo scaling-in (`max_contratti_lato`), ne'
  con SetStopLoss / SetProfitTarget: ValueError. La quantita' puo' essere frazionaria e diversa a ogni ingresso
  (la decide la strategia nel `buy`).
- Gambe parziali / ribilanciamento (18/12/2026), SPENTE di default: l'attributo di classe `gambe_parziali = True`
  (o `Motore(..., gambe=True)`), solo con `posizioni_per_nome`. `ctx.ribilancia('DC5', q)` mette un ordine a mercato
  (o `tipo='chiusura'`) che porta la sotto-posizione aperta 'DC5' alla quantita' q (> 0): all'esecuzione compra o vende
  la differenza fra q e la quantita' di quel momento (se 'DC5' non e' aperta, o la differenza e' zero, non fa niente).
  Non chiude il trade e non ne apre uno nuovo: il Trade resta UNO per coppia ingresso/uscita. `Trade.fills` ha ogni
  eseguito prima dell'uscita: (t, prezzo, qta, nome) con qta > 0 se la posizione cresce e qta < 0 se cala, nel verso
  del trade. `Trade.qta` e' la quantita' ancora aperta (all'uscita, quella chiusa), `p_in` il prezzo medio delle gambe
  che la fanno crescere. Il P&L e' la somma di tutti gli eseguiti, esatto con quantita' frazionarie:
  lordo = sum(-lato*q*p) sulle gambe + lato*qta*p_out; commissione fissa = comm_lato x volume eseguito, percentuale =
  comm_pct x controvalore eseguito, volume e controvalore su ingresso, gambe e uscita. `Trade.qta_eq` = volume/2 (la
  quantita' che pagherebbe gli stessi costi in un giro ingresso/uscita: e' la colonna Contracts del report, cosi' lo
  slippage per lato del Lab, che scala con la quantita', e' esatto su ogni eseguito) e `Trade.punti` = lordo/qta_eq.
  Senza gambe in calo (o a modo spento) il Trade e' quello di sempre, bit per bit.
- P&L in punti; i dollari li fa `Trade.dollari` con valore del punto e commissione per lato: fissa in $ per
  contratto (`comm_lato`, i future) e/o in percentuale del controvalore (`comm_pct`, 15/12/2026: i perpetual crypto,
  dove la commissione è una quota del nozionale; 0,05 = 0,05% per lato).
"""
import datetime as dt, math


class Ordine:
    __slots__ = ('tipo', 'lato', 'qta', 'prezzo', 'nome', 'uscita', 'da', 'ribil')

    def __init__(self, tipo, lato, qta, prezzo, nome, uscita, da=None, ribil=False):
        self.ribil = ribil                       # gambe parziali: qta e' la quantita' obiettivo della sotto-posizione `nome`
        self.tipo, self.lato, self.qta, self.prezzo, self.nome, self.uscita = tipo, lato, qta, prezzo, nome, uscita
        self.da = da                             # From Entry: il nome dell'ingresso che l'uscita chiude (per_nome)


class Trade:
    __slots__ = ('lato', 'qta', 't_in', 'p_in', 'nome_in', 't_out', 'p_out', 'nome_out', 'su', 'giu', 'fills')

    def __init__(self, lato, qta, t_in, p_in, nome_in):
        self.lato, self.qta, self.t_in, self.p_in, self.nome_in = lato, qta, t_in, p_in, nome_in
        self.fills = [(t_in, p_in, qta, nome_in)]    # le gambe d'ingresso; p_in e' la media ponderata
        self.t_out = self.p_out = self.nome_out = None
        self.su = self.giu = 0.0                 # escursione favorevole / avversa, in punti

    @property
    def parziali(self):
        """Ci sono gambe in calo (ribilanciamento): il P&L non e' piu' (p_out - p_in) x qta."""
        return any(f[2] < 0 for f in self.fills)

    @property
    def volume(self):
        """Quantita' eseguita in tutto, a chiusura avvenuta: ingresso, gambe e uscita."""
        return sum(abs(f[2]) for f in self.fills) + self.qta

    @property
    def qta_eq(self):
        """La quantita' che, in un giro ingresso/uscita, paga gli stessi costi: volume/2. Uguale a `qta` senza gambe in calo."""
        return self.volume / 2 if self.parziali else self.qta

    @property
    def lordo(self):
        """P&L lordo in punti x quantita' (prezzo x quantita'), somma di tutti gli eseguiti, a chiusura avvenuta."""
        if not self.parziali:
            return (self.p_out - self.p_in) * self.lato * self.qta
        return self.lato * (sum(-f[2] * f[1] for f in self.fills) + self.qta * self.p_out)

    @property
    def punti(self):
        if self.parziali:
            return self.lordo / self.qta_eq
        return (self.p_out - self.p_in) * self.lato

    def dollari(self, punto, comm_lato, comm_pct=0.0):
        if self.parziali:
            vol = self.volume
            nozionale = sum(abs(f[2]) * f[1] for f in self.fills) + self.qta * self.p_out
            pct = comm_pct / 100 * nozionale * punto if comm_pct else 0.0
            return self.lordo * punto - comm_lato * vol - pct
        pct = comm_pct / 100 * (self.p_in + self.p_out) * punto * self.qta if comm_pct else 0.0
        return self.punti * punto * self.qta - 2 * comm_lato * self.qta - pct

    def __repr__(self):
        return 'Trade(%s %+d %s@%.2f -> %s %s@%.2f = %.2f pt)' % (
            self.nome_in, self.lato, self.t_in, self.p_in, self.nome_out, self.t_out, self.p_out, self.punti)


class Contesto:
    """Quello che la strategia vede alla chiusura della barra i."""

    def __init__(self, barre, punto, comm_lato, comm_pct=0.0):
        self.barre = barre
        self.i = 0
        self.pos = 0                 # contratti con segno
        self.trade = None            # trade aperto
        self.chiusi = []
        self.ordini = []
        self.punto, self.comm_lato, self.comm_pct = punto, comm_lato, comm_pct
        self.stop_pts = self.target_pts = None      # SetStopLoss / SetProfitTarget, in punti
        self.molt = 1                # moltiplicatore dei contratti (x10); lo imposta il Motore
        self.per_nome = False        # posizioni per nome d'ingresso; lo imposta il Motore
        self.gambe = False           # gambe parziali (ribilanciamento); lo imposta il Motore
        self._aperti = {}            # per_nome: {nome d'ingresso: Trade}

    # --- stato, nomi di EasyLanguage ---
    @property
    def market_position(self):
        return (self.pos > 0) - (self.pos < 0)

    @property
    def contratti(self):
        """Contratti aperti (senza segno) nelle unita' della strategia: indipendente da molt."""
        if self.per_nome:
            return abs(self.pos) / self.molt
        return abs(self.pos) // self.molt

    @property
    def aperti(self):
        """Le sotto-posizioni aperte: {nome d'ingresso: Trade}."""
        if self.per_nome:
            return dict(self._aperti)
        return {self.trade.nome_in: self.trade} if self.trade else {}

    @property
    def entry_price(self):
        return self.trade.p_in if self.trade else 0.0

    @property
    def total_trades(self):
        return len(self.chiusi)

    def position_profit(self, n=1):
        """PositionProfit(n): P&L in $ del trade chiuso n posizioni fa, commissioni comprese."""
        if len(self.chiusi) < n:
            return 0.0
        return self.chiusi[-n].dollari(self.punto, self.comm_lato, self.comm_pct)

    def b(self, k=0):
        return self.barre[self.i - k]

    # --- SetStopLoss / SetProfitTarget di MC: in punti dal prezzo d'ingresso, attivi gia' sulla barra d'ingresso ---
    def set_stop_loss(self, punti):
        if self.per_nome:
            raise ValueError('SetStopLoss non si combina con posizioni_per_nome')
        self.stop_pts = punti

    def set_profit_target(self, punti):
        if self.per_nome:
            raise ValueError('SetProfitTarget non si combina con posizioni_per_nome')
        self.target_pts = punti

    # --- ordini per la barra dopo ---
    def buy(self, nome, qta=1, prezzo=None, tipo='mercato'):
        self.ordini.append(Ordine(tipo, 1, qta, prezzo, nome, False))

    def sell_short(self, nome, qta=1, prezzo=None, tipo='mercato'):
        self.ordini.append(Ordine(tipo, -1, qta, prezzo, nome, False))

    def ribilancia(self, nome, qta, tipo='mercato'):
        """Gambe parziali: porta la sotto-posizione aperta `nome` alla quantita' `qta` (> 0), comprando o vendendo la
        differenza al momento dell'esecuzione. Non chiude e non apre trade (per uscire c'e' sell / buy_to_cover)."""
        if not self.gambe:
            raise ValueError('ribilancia richiede gambe_parziali = True (e posizioni_per_nome)')
        if tipo not in ('mercato', 'chiusura'):
            raise ValueError('ribilancia: solo a mercato o alla chiusura')
        if not qta > 0:
            raise ValueError('ribilancia: la quantita\' obiettivo deve essere > 0 (per uscire: sell / buy_to_cover)')
        self.ordini.append(Ordine(tipo, 0, qta, None, nome, False, nome, True))

    def sell(self, nome, prezzo=None, tipo='mercato', da=None):
        self.ordini.append(Ordine(tipo, -1, 0, prezzo, nome, True, da))

    def buy_to_cover(self, nome, prezzo=None, tipo='mercato', da=None):
        self.ordini.append(Ordine(tipo, 1, 0, prezzo, nome, True, da))


def _percorso(o, h, l, c):
    return (o, h, l, c) if abs(o - h) <= abs(o - l) else (o, l, h, c)


class Motore:
    def __init__(self, barre, strategia, punto=20.0, comm_lato=0.0, tick=0.25, esci_a_chiusura=True,
                 pausa_sessione=dt.timedelta(minutes=30), molt=1, comm_pct=0.0, max_lato=None, per_nome=None, gambe=None):
        self.barre, self.s, self.tick, self.molt = barre, strategia, tick, molt
        self.ctx = Contesto(barre, punto, comm_lato, comm_pct)
        self.ctx.molt = molt
        # scaling-in: contratti massimi per lato; 1 = niente piramidi (default). Dalla strategia: max_contratti_lato.
        self.max_lato = int(max_lato if max_lato is not None else getattr(strategia, 'max_contratti_lato', 1))
        if self.max_lato < 1:
            raise ValueError('max_contratti_lato deve essere >= 1')
        self.per_nome = bool(per_nome if per_nome is not None else getattr(strategia, 'posizioni_per_nome', False))
        if self.per_nome and self.max_lato > 1:
            raise ValueError('posizioni_per_nome e max_contratti_lato > 1 non si combinano')
        self.ctx.per_nome = self.per_nome
        self.gambe = bool(gambe if gambe is not None else getattr(strategia, 'gambe_parziali', False))
        if self.gambe and not self.per_nome:
            raise ValueError('gambe_parziali richiede posizioni_per_nome')
        self.ctx.gambe = self.gambe
        self.esci_a_chiusura, self.pausa = esci_a_chiusura, pausa_sessione

    # --- esecuzione ---
    def _apri(self, lato, qta, t, p, nome):
        ctx = self.ctx
        qta *= self.molt                         # molt 10: il test di scaling x10 dello Stage 1
        ctx.pos = lato * qta
        ctx.trade = Trade(lato, qta, t, p, nome)

    def _cabe(self, o):
        """Un ordine d'ingresso nello stesso verso della posizione: lo scaling-in e' acceso e ci sta?"""
        return self.max_lato > 1 and abs(self.ctx.pos) + o.qta * self.molt <= self.max_lato * self.molt

    def _aggiungi(self, t, p, qta, nome):
        """Un'altra gamba sullo stesso lato: lo stesso Trade, prezzo medio ponderato."""
        ctx = self.ctx
        tr, q = ctx.trade, qta * self.molt
        tr.p_in = (tr.p_in * tr.qta + p * q) / (tr.qta + q)
        tr.qta += q
        tr.fills.append((t, p, q, nome))
        ctx.pos = tr.lato * tr.qta

    def _chiudi_uno(self, tr, t, p, nome):
        """per_nome: chiude la sotto-posizione tr."""
        ctx = self.ctx
        tr.t_out, tr.p_out, tr.nome_out = t, p, nome
        ctx.chiusi.append(tr)
        del ctx._aperti[tr.nome_in]
        ctx.pos = sum(x.lato * x.qta for x in ctx._aperti.values())
        ctx.trade = next(reversed(ctx._aperti.values())) if ctx._aperti else None

    def _ribilancia(self, o, t, p):
        """Gambe parziali: la sotto-posizione o.nome alla quantita' obiettivo; la differenza e' una gamba del suo Trade."""
        ctx = self.ctx
        tr = ctx._aperti.get(o.nome)
        if tr is None:
            return False
        d = o.qta * self.molt - tr.qta
        if abs(d) <= 1e-12 * max(tr.qta, 1.0):
            return False
        if d > 0:                                # cresce: il prezzo medio d'ingresso si aggiorna
            tr.p_in = (tr.p_in * tr.qta + p * d) / (tr.qta + d)
        tr.fills.append((t, p, d, o.nome))
        tr.qta += d
        ctx.pos = sum(x.lato * x.qta for x in ctx._aperti.values())
        return True

    def _esegui_nome(self, o, t, p):
        ctx = self.ctx
        if o.ribil:
            return self._ribilancia(o, t, p)
        if o.uscita:
            if o.da is not None:
                tr = ctx._aperti.get(o.da)
                bersagli = [tr] if tr is not None and tr.lato != o.lato else []
            else:
                bersagli = [x for x in ctx._aperti.values() if x.lato != o.lato]
            for tr in bersagli:
                self._chiudi_uno(tr, t, p, o.nome)
            return bool(bersagli)
        for tr in [x for x in ctx._aperti.values() if x.lato != o.lato]:     # inversione
            self._chiudi_uno(tr, t, p, o.nome)
        if o.nome in ctx._aperti:                # gia' aperta con quel nome: niente piramidi
            return False
        tr = Trade(o.lato, o.qta * self.molt, t, p, o.nome)
        ctx._aperti[o.nome] = tr
        ctx.trade = tr
        ctx.pos = sum(x.lato * x.qta for x in ctx._aperti.values())
        return True

    def _chiudi(self, t, p, nome):
        ctx = self.ctx
        if self.per_nome:                        # EOD, FINE: tutte le sotto-posizioni, ognuna col suo ingresso
            for tr in list(ctx._aperti.values()):
                self._chiudi_uno(tr, t, p, nome)
            return
        tr = ctx.trade
        tr.t_out, tr.p_out, tr.nome_out = t, p, nome
        ctx.chiusi.append(tr)
        ctx.trade, ctx.pos = None, 0

    def _esegui(self, o, t, p):
        """Un ordine scattato al prezzo p. Ritorna True se ha cambiato la posizione."""
        ctx = self.ctx
        if self.per_nome:
            return self._esegui_nome(o, t, p)
        mp = ctx.market_position
        if o.uscita:
            if mp == 0 or mp == o.lato:          # Sell da long, BuyToCover da short
                return False
            self._chiudi(t, p, o.nome)
            return True
        if mp == o.lato:                         # gia' dentro da quel lato: niente piramidi, salvo scaling-in
            if not self._cabe(o):
                return False
            self._aggiungi(t, p, o.qta, o.nome)
            return True
        if mp != 0:                              # inversione
            self._chiudi(t, p, o.nome)
        self._apri(o.lato, o.qta, t, p, o.nome)
        return True

    def _scatta(self, o, a, b, primo):
        """Prezzo a cui l'ordine o scatta sul tratto a -> b (primo: a e' l'apertura del minuto)."""
        compra = o.lato > 0
        if o.tipo == 'stop':
            if compra:
                if primo and a >= o.prezzo:
                    return a
                if b >= o.prezzo > a:
                    return o.prezzo
            else:
                if primo and a <= o.prezzo:
                    return a
                if b <= o.prezzo < a:
                    return o.prezzo
        else:                                    # limite
            if compra:
                if primo and a <= o.prezzo:
                    return a
                if b <= o.prezzo < a:
                    return o.prezzo
            else:
                if primo and a >= o.prezzo:
                    return a
                if b >= o.prezzo > a:
                    return o.prezzo
        return None

    def _attivo(self, o):
        if self.per_nome:
            aperti = self.ctx._aperti
            if o.ribil:
                return o.nome in aperti
            if o.uscita:
                if o.da is not None:
                    return o.da in aperti and aperti[o.da].lato != o.lato
                return any(x.lato != o.lato for x in aperti.values())
            return o.nome not in aperti or aperti[o.nome].lato != o.lato
        mp = self.ctx.market_position
        if o.uscita:
            return mp != 0 and mp != o.lato
        return mp != o.lato or self._cabe(o)

    def _speciali(self):
        """Stop e target di SetStopLoss / SetProfitTarget per il trade aperto, dal suo prezzo d'ingresso."""
        ctx, out = self.ctx, []
        tr = ctx.trade
        if tr is None or self.per_nome:
            return out
        if ctx.stop_pts:
            out.append(Ordine('stop', -tr.lato, 0, tr.p_in - tr.lato * ctx.stop_pts, 'StopLoss', True))
        if ctx.target_pts:
            out.append(Ordine('limite', -tr.lato, 0, tr.p_in + tr.lato * ctx.target_pts, 'ProfitTarget', True))
        return out

    def _barra(self, bar, ordini):
        ctx = self.ctx
        prima = ctx.market_position
        for o in [o for o in ordini if o.tipo == 'mercato']:
            self._esegui(o, bar.t, bar.o)
        pend = [o for o in ordini if o.tipo != 'mercato'] + self._speciali()
        if self.max_lato > 1 and prima and not ctx.market_position:     # chiuso a mercato: il ciclo e' finito
            pend = [o for o in pend if o.uscita or o.lato != prima]
        for o in pend:                           # al tick, nel verso prudente, come MC
            q = o.prezzo / self.tick
            su = (o.tipo == 'stop') == (o.lato > 0)      # buy stop e sell limit in su
            o.prezzo = (math.ceil(q - 1e-9) if su else math.floor(q + 1e-9)) * self.tick
        for o1, h1, l1, c1 in bar.sub:
            for tr in (list(ctx._aperti.values()) if self.per_nome else [ctx.trade] if ctx.trade else []):
                # escursioni dei trade aperti
                fav = (h1 - tr.p_in) if tr.lato > 0 else (tr.p_in - l1)
                avv = (l1 - tr.p_in) if tr.lato > 0 else (tr.p_in - h1)
                tr.su, tr.giu = max(tr.su, fav), min(tr.giu, avv)
            if not pend:
                continue
            p = _percorso(o1, h1, l1, c1)
            for k in range(3):
                a, b, primo = p[k], p[k + 1], k == 0
                # tutti gli ordini attivi che scattano su questo tratto; vince il primo toccato
                while True:
                    cand = []
                    for o in pend:
                        if not self._attivo(o):
                            continue
                        px = self._scatta(o, a, b, primo)
                        if px is not None:
                            cand.append((abs(px - a), px, o))
                    if not cand:
                        break
                    cand.sort(key=lambda x: x[0])
                    _, px, o = cand[0]
                    pend.remove(o)
                    prima = ctx.market_position
                    self._esegui(o, bar.t, px)
                    if self.max_lato > 1 and prima and not ctx.market_position:   # ciclo chiuso: via i limit residui
                        pend[:] = [x for x in pend if x.uscita or x.lato != prima]
                    # il resto del tratto riparte dal fill; con lo scaling-in un fill all'apertura (gap) lascia il
                    # prezzo all'apertura: anche l'altra gamba, gia' oltre il suo limite, entra a quel prezzo
                    a, primo = px, primo and px == a and self.max_lato > 1

    def gira(self, dal=None):
        """dal: datetime da cui la strategia puo' operare (prima solo riscaldamento)."""
        ctx, n = self.ctx, len(self.barre)
        for i, bar in enumerate(self.barre):
            ordini, ctx.ordini = ctx.ordini, []
            if dal is None or bar.t >= dal:
                self._barra(bar, ordini)
            ctx.i = i
            self.s.su_barra(ctx)
            subito = [o for o in ctx.ordini if o.tipo == 'chiusura']     # this bar on close
            if subito:
                ctx.ordini = [o for o in ctx.ordini if o.tipo != 'chiusura']
                if dal is None or bar.t >= dal:
                    for o in subito:
                        self._esegui(o, bar.t, bar.c)
            if dal is not None and bar.t < dal:
                ctx.ordini = []
            ultima = i == n - 1 or self.barre[i + 1].ini - bar.t > self.pausa   # pausa dopo la barra, non fra le etichette
            if self.esci_a_chiusura and ultima and ctx.trade:
                self._chiudi(bar.t, bar.c, 'EOD')
                ctx.ordini = []
        if ctx.trade:                            # aperto a fine dati: chiuso all'ultimo close
            self._chiudi(self.barre[-1].t, self.barre[-1].c, 'FINE')
        if self.per_nome:                        # come la List of Trades di MC: per ingresso
            ctx.chiusi.sort(key=lambda x: x.t_in)
        return ctx.chiusi
