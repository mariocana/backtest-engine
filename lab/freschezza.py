"""Quando i numeri in avanti del Paperlab sono vecchi (28/12/2026).

`al` è l'ultimo giorno completo calcolato: l'ultimo giorno dei dati meno uno. Un giorno D diventa `al` solo quando
arriva il primo minuto dopo D, cioè alla mezzanotte di Chicago se la seduta continua, altrimenti alla riapertura
(domenica o la sera della festa, alle 17:00). I dati sono vecchi se `al` è prima dell'ultimo giorno che a quest'ora,
con un margine per l'arrivo, doveva esserci: così weekend e feste non danno falsi allarmi.

Futures CME (NQ, ES, GC, CL): la seduta di un giorno di borsa T va dalle 17:00 di T-1 alle 16:00 di T. Senza seduta
solo Capodanno, Venerdì Santo e Natale: nelle altre feste Globex apre, con orario ridotto. Crypto: tutti i giorni.
"""
from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

CT = ZoneInfo("America/Chicago")
MARGINE = dt.timedelta(hours=6)          # il recente arriva ogni ora, poi c'è il giro
CRYPTO = ("BTCUSDT",)
UN_GIORNO = dt.timedelta(days=1)


def _pasqua(anno: int) -> dt.date:
    a, b, c = anno % 19, anno // 100, anno % 100
    d, e = divmod(b, 4)
    h = (19 * a + b - d - (b - (b + 8) // 25 + 1) // 3 + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    mese, giorno = divmod(h + l - 7 * m + 114, 31)
    return dt.date(anno, mese, giorno + 1)


def _chiuso(d: dt.date) -> bool:
    """Un giorno senza seduta sui futures CME."""
    if d.weekday() >= 5:
        return True
    natale = dt.date(d.year, 12, 25)                     # di sabato si fa il venerdì, di domenica il lunedì
    natale += {5: -1, 6: 1}.get(natale.weekday(), 0) * UN_GIORNO
    capodanno = dt.date(d.year, 1, 1)                    # di domenica si fa il lunedì, di sabato niente
    if capodanno.weekday() == 6:
        capodanno += UN_GIORNO
    return d in (natale, capodanno, _pasqua(d.year) - 2 * UN_GIORNO)


def _arriva(d: dt.date) -> dt.datetime:
    """Il primo istante di mercato aperto dopo il giorno d (ora di Chicago)."""
    mezzanotte = dt.datetime.combine(d + UN_GIORNO, dt.time(0, 0), CT)
    t = d + UN_GIORNO                                    # il primo giorno di borsa dopo d
    while _chiuso(t):
        t += UN_GIORNO
    return max(mezzanotte, dt.datetime.combine(t - UN_GIORNO, dt.time(17, 0), CT))


def atteso(mercato: str, ora: dt.datetime | None = None) -> dt.date:
    """L'ultimo giorno che a quest'ora deve già essere in `al`."""
    ora = (ora or dt.datetime.now(dt.timezone.utc)).astimezone(CT)
    d = ora.date()
    while True:
        d -= UN_GIORNO
        if mercato in CRYPTO:
            arrivo = dt.datetime.combine(d + UN_GIORNO, dt.time(0, 0), CT)
        elif _chiuso(d) and _chiuso(d + UN_GIORNO):      # nessun minuto quel giorno (sabato, Natale)
            continue
        else:
            arrivo = _arriva(d)
        if arrivo + MARGINE <= ora:
            return d


def vecchi(mercato: str, al: dt.date | str | None, ora: dt.datetime | None = None,
           fino: dt.date | str | None = None) -> bool:
    """I dati di un mercato calcolati fino ad `al` sono vecchi? fino: il modello è uscito dal book quel giorno, e
    fermo al giorno prima è giusto."""
    if al is None:
        return False
    al = dt.date.fromisoformat(al) if isinstance(al, str) else al
    fino = dt.date.fromisoformat(fino) if isinstance(fino, str) else fino
    if fino is not None and al >= fino - UN_GIORNO:
        return False
    return al < atteso(mercato, ora)
