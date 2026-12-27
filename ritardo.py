"""Ritardo di una barra: quanto vantaggio resta se ogni ingresso arriva una barra dopo.

Il motore non cambia: `MotoreRitardo` e' una sottoclasse usata solo da questo controllo. La regola e' una sola: un
ingresso che il motore eseguirebbe nella barra X resta in attesa, e lo stesso ordine (stesso tipo e prezzo) lavora
nella barra X+1.

Per tipo d'ordine:
- mercato: apertura di X+1 invece che di X;
- this bar on close: chiusura di X+1 invece che di X;
- stop e limite: l'ordine scattato in X torna attivo in X+1 allo stesso prezzo. All'apertura se il prezzo e' ancora
  oltre (stop) o ancora buono (limite), altrimenti al primo tocco dentro la barra; se non succede l'ingresso e' perso
  («prezzo») e la strategia puo' riprovare come farebbe da sola;
- ordini ripetuti a ogni barra: il ritardo conta da quando l'ordine SCATTA, non da quando viene piazzato (uno stop
  ripetuto reso attivo una barra dopo sarebbe quasi sempre lo stesso ordine, e il controllo non proverebbe niente).

Le uscite non si ritardano: quelle della strategia sulla posizione aperta, SetStopLoss / SetProfitTarget e le
protezioni messe insieme all'ingresso, che viaggiano con lui. In un'inversione la posizione aperta
si chiude subito e si rinvia solo l'apertura dell'altro verso.

L'ingresso rinviato decade:
- «sessione»: la barra X+1 e' di un'altra sessione (solo per chi chiude a fine sessione);
- «segnale»: prima che sia eseguito la strategia chiede a mercato di uscire o di girarsi: il segnale dura meno di
  una barra di ritardo.

Stato interno: per gli ingressi a mercato e alla chiusura, in attesa la strategia vede la posizione come se fosse
stata eseguita in orario (stesso prezzo), cosi' i suoi contatori (trade del giorno, «gia' dentro») restano quelli
della regola e non riemette l'ordine. Gli stop e i limite che decide in quel momento si scartano: sono calcolati sul
prezzo in orario, e in orario non c'erano nella barra d'ingresso. Per stop e limite vede la verita': l'ordine puo' ancora non eseguirsi.
Limite: una strategia che congela in una variabile il prezzo d'ingresso alla prima barra in posizione tiene quello
in orario; e due ingressi nella stessa barra diventano uno (il primo).

«non verificabile», senza numeri: posizioni per nome, scaling-in, gambe parziali; nessun trade; piu' di un terzo
degli ingressi rinviati perso per «sessione» o «segnale»; nessun trade col ritardo; la strategia si ferma.
"""
from __future__ import annotations

from motore import Motore, Ordine, Trade

PERSI_MAX = 1 / 3                     # quota di ingressi rinviati persi per sessione o segnale oltre cui non si dice niente


class Rinviato(Ordine):
    """Un ingresso gia' rinviato: quando scatta si esegue."""
    __slots__ = ()


def _copia(o, cls=Ordine):
    return cls(o.tipo, o.lato, o.qta, o.prezzo, o.nome, o.uscita, o.da, o.ribil)


class Attesa:
    def __init__(self, ordine, t, prezzo, barra):
        self.ordine, self.t, self.prezzo, self.barra = ordine, t, prezzo, barra     # t, prezzo: l'eseguito in orario
        self.protezioni = []


class MotoreRitardo(Motore):
    def __init__(self, barre, strategia, **kw):
        super().__init__(barre, _Vista(strategia, self), **kw)
        self.attesa = None
        self.conta = {'rinviati': 0, 'eseguiti': 0, 'sessione': 0, 'segnale': 0, 'prezzo': 0}
        self._fatto = False

    def _esegui(self, o, t, p):
        ctx = self.ctx
        if o.uscita or o.ribil:
            return super()._esegui(o, t, p)
        if isinstance(o, Rinviato):
            fatto = super()._esegui(o, t, p)
            if fatto:
                self._fatto = True
                self.attesa = None          # quello che era scattato mentre aspettava decade
            return fatto
        mp = ctx.market_position
        if mp == o.lato:
            return False
        if mp != 0:                         # inversione: l'uscita non aspetta
            self._chiudi(t, p, o.nome)
        if self.attesa is None:             # in orario sarebbe stato eseguito adesso
            barra = ctx.i + 1 if o.tipo != 'chiusura' else ctx.i       # in _barra ctx.i e' ancora la barra prima
            self.attesa = Attesa(_copia(o, Rinviato), t, p, barra)
        return mp != 0

    def _nuova_sessione(self, i):
        """La barra i comincia una sessione nuova rispetto alla i-1."""
        return bool(self.esci_a_chiusura and 0 < i < len(self.barre)
                    and self.barre[i].ini - self.barre[i - 1].t > self.pausa)

    def _decade(self, lato, ordini):
        """La strategia vuole a mercato uscire da quel verso o entrare nell'altro."""
        return any(o.tipo in ('mercato', 'chiusura') and o.lato == -lato and not isinstance(o, Rinviato)
                   for o in ordini)

    def _barra(self, bar, ordini):
        dovuto = None
        if self.attesa and self.attesa.ordine.tipo != 'chiusura':     # la chiusura la porta _Vista
            dovuto, self.attesa = self.attesa, None
            lato = dovuto.ordine.lato
            self.conta['rinviati'] += 1
            if self._nuova_sessione(self.ctx.i + 1):
                self.conta['sessione'] += 1
                dovuto = None
            elif self._decade(lato, ordini):
                self.conta['segnale'] += 1
                dovuto = None
            else:
                if not any(o.uscita and o.lato == -lato for o in ordini):
                    ordini = ordini + [_copia(o) for o in dovuto.protezioni]
                ordini = [dovuto.ordine] + ordini
        self._fatto = False
        super()._barra(bar, ordini)
        if dovuto:
            self.conta['eseguiti' if self._fatto else 'prezzo'] += 1
        if self.attesa:                     # nata in questa barra: le protezioni messe insieme viaggiano con lei
            self.attesa.protezioni = [_copia(o) for o in ordini if o.uscita and o.lato == -self.attesa.ordine.lato
                                      and o.tipo in ('stop', 'limite')]


class _Vista:
    """La strategia, che per gli ingressi a mercato in attesa vede la posizione come in orario. Porta anche
    l'ingresso «this bar on close» rinviato alla chiusura della barra dopo."""

    def __init__(self, strategia, motore):
        self._s, self._m = strategia, motore

    def su_barra(self, ctx):
        m, i = self._m, ctx.i
        a = m.attesa
        chiusura = a if a and a.ordine.tipo == 'chiusura' and a.barra == i - 1 else None
        if chiusura and m._nuova_sessione(i):
            m.attesa = chiusura = a = None
            m.conta['rinviati'] += 1
            m.conta['sessione'] += 1
        mostra = (a is not None and ctx.market_position == 0
                  and (chiusura is not None or (a.ordine.tipo == 'mercato' and not m._nuova_sessione(i + 1))))
        if mostra:
            o = a.ordine
            vero = ctx.trade, ctx.pos
            ctx.trade = Trade(o.lato, o.qta * m.molt, a.t, a.prezzo, o.nome)
            ctx.pos = o.lato * o.qta * m.molt
        try:
            self._s.su_barra(ctx)
        finally:
            if mostra:
                ctx.trade, ctx.pos = vero
        if mostra:
            # stop e limite decisi guardando la posizione in orario non valgono per l'ingresso vero, che ha un altro
            # prezzo: nella sua barra d'ingresso restano solo le protezioni messe insieme all'ordine, come in orario.
            # Le uscite a mercato restano: dicono che il segnale e' finito
            ctx.ordini = [o for o in ctx.ordini
                          if not (o.uscita and o.lato == -a.ordine.lato and o.tipo in ('stop', 'limite'))]
        if chiusura:
            m.attesa = None
            m.conta['rinviati'] += 1
            if m._decade(chiusura.ordine.lato, ctx.ordini):
                m.conta['segnale'] += 1
            else:
                m.conta['eseguiti'] += 1
                ctx.ordini.insert(0, chiusura.ordine)
                ctx.ordini += [_copia(o) for o in chiusura.protezioni]


# ---------------------------------------------------------------- il confronto

def non_applicabile(classe) -> str | None:
    """Il motivo per cui su questa strategia il ritardo non ha senso, o None."""
    if getattr(classe, 'posizioni_per_nome', False):
        return 'posizioni per nome d\'ingresso: il ritardo di una sotto-posizione non e\' definito'
    if int(getattr(classe, 'max_contratti_lato', 1)) > 1:
        return 'scaling-in: il ritardo delle gambe non e\' definito'
    if getattr(classe, 'gambe_parziali', False):
        return 'gambe parziali (ribilanciamento): il ritardo non e\' definito'
    return None


def riassunto(dollari) -> dict:
    vinti, persi = sum(x for x in dollari if x > 0), -sum(x for x in dollari if x < 0)
    n, netto = len(dollari), sum(dollari)
    return {'trade': n, 'netto': round(netto, 2), 'pf': round(vinti / persi, 3) if persi > 0 else None,
            'media': round(netto / n, 2) if n else None}


def non_verificabile(motivo, n_trade=None, conta=None) -> dict:
    return {'trade': n_trade, 'esito': 'non verificabile', 'motivo': motivo, 'ingressi': conta}


def confronto(normale, ritardato, conta) -> dict:
    """normale, ritardato: i dollari netti per trade delle due run; conta: MotoreRitardo.conta."""
    n = len(normale)
    if not n:
        return non_verificabile('nessun trade in-sample', 0)
    if not conta['rinviati']:
        return non_verificabile('nessun ingresso rinviato', n, conta)
    persi = conta['sessione'] + conta['segnale']
    if persi > conta['rinviati'] * PERSI_MAX:
        return non_verificabile(
            'il segnale dura meno di una barra di ritardo: %d ingressi su %d non arriverebbero (%d a sessione finita, '
            '%d con uscita o inversione gia\' chiesta)' % (persi, conta['rinviati'], conta['sessione'], conta['segnale']),
            n, conta)
    if not ritardato:
        return non_verificabile('nessun trade con il ritardo', n, conta)
    a, b = riassunto(normale), riassunto(ritardato)
    return {'trade': n, 'esito': 'misurato', 'normale': a, 'ritardato': b, 'ingressi': conta,
            'resta_pct': round(100 * b['netto'] / a['netto'], 1) if a['netto'] > 0 else None}
