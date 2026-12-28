"""I numeri di un report, dai suoi trade: quelli che il Lab Terminal del video mostra per ogni strategia
(N, trade al giorno, PF, win rate, netto, max drawdown, anno per anno), più il t della media che usa la pipeline.

Un report non cambia mai (append-only): i numeri si calcolano una volta e si tengono in memoria.
"""
from __future__ import annotations

import datetime as dt
import math

import psycopg

import misura

from lab import impostazioni

_CACHE: dict[int, dict] = {}


def _giorni_lavorativi(dal: dt.date, al: dt.date) -> int:
    n, g = 0, dal
    while g <= al:
        n += g.weekday() < 5
        g += dt.timedelta(days=1)
    return max(n, 1)


def calcola(trade: list[tuple]) -> dict:
    """`trade`: (t_in, t_out, profitto) in ordine. Netto per 1 contratto come nel report (i costi sono dentro)."""
    if not trade:
        return {"n": 0}
    p = [float(x[2]) for x in trade]
    n, netto = len(p), sum(p)
    vinti, persi = [x for x in p if x > 0], [x for x in p if x < 0]
    media = netto / n
    sd = math.sqrt(sum((x - media) ** 2 for x in p) / (n - 1)) if n > 1 else 0.0
    eq = picco = dd = 0.0
    per_giorno: dict[dt.date, float] = {}
    per_anno: dict[int, float] = {}
    for t_in, t_out, x in sorted(trade, key=lambda r: r[1] or r[0]):
        eq += float(x)
        picco = max(picco, eq)
        dd = max(dd, picco - eq)
        g = (t_out or t_in).date()
        per_giorno[g] = per_giorno.get(g, 0.0) + float(x)
        per_anno[g.year] = per_anno.get(g.year, 0.0) + float(x)
    dal, al = min(r[0] for r in trade).date(), max((r[1] or r[0]) for r in trade).date()
    return {
        "n": n, "netto": round(netto, 2), "media": round(media, 2),
        "pf": round(sum(vinti) / -sum(persi), 3) if persi else None,
        "win": round(len(vinti) / n, 4),
        "rr": round((sum(vinti) / len(vinti)) / (-sum(persi) / len(persi)), 3) if vinti and persi else None,
        "t": round(media / (sd / math.sqrt(n)), 2) if sd > 0 else None,
        "max_dd": round(dd, 2), "giorno_peggiore": round(min(per_giorno.values()), 2),
        "trade_al_giorno": round(n / _giorni_lavorativi(dal, al), 3),
        "dal": dal.isoformat(), "al": al.isoformat(),
        "anni": {str(a): round(v, 2) for a, v in sorted(per_anno.items())},
        **{k: (round(v, 3) if isinstance(v, float) else v) for k, v in misura.senza_migliori(p).items()},
    }


def _data_iso(v) -> dt.date | None:
    try:
        return dt.date.fromisoformat(str(v).strip()[:10])
    except ValueError:
        return None


def _data_el(v) -> dt.date | None:
    """TradeStartEL / TradeEndEL (1AAMMGG). Vuoto o 0: non dichiarata."""
    try:
        n = int(float(v))
        return dt.date(1900 + n // 10000, (n // 100) % 100, n % 100)
    except (TypeError, ValueError, OverflowError):
        return None


def periodo(settings: dict, dal_trade: str, al_trade: str, esportato: dt.date | None = None) -> tuple[str, str]:
    """Il periodo che il report copre. Il motore lo dichiara (riga Finestra). MultiCharts no: Start Date ed End Date
    sono il primo e l'ultimo trade, e TradeStartEL / TradeEndEL valgono solo se i dati ci arrivano (entro 31 giorni,
    come in check_report), mai oltre il giorno dell'export. Senza niente: primo e ultimo trade."""
    if "->" in (finestra := str(settings.get("Finestra") or "")):
        a, b = (_data_iso(x) for x in finestra.split("->", 1))
        if a and b:
            return a.isoformat(), b.isoformat()
    primo = _data_iso(settings.get("Start Date")) or dt.date.fromisoformat(dal_trade)
    ultimo = _data_iso(settings.get("End Date")) or dt.date.fromisoformat(al_trade)
    inizio, fine = _data_el(settings.get("TradeStartEL")), _data_el(settings.get("TradeEndEL"))
    if inizio and (primo - inizio).days <= 31:
        primo = inizio
    if fine and (fine - ultimo).days <= 31:
        ultimo = min(fine, esportato) if esportato else fine        # dopo l'export non ci sono dati
    return primo.isoformat(), ultimo.isoformat()


def di_report(conn: psycopg.Connection, report_id: int) -> dict:
    """I numeri e il periodo coperto (periodo_dal, periodo_al) di un report."""
    if report_id not in _CACHE:
        rows = conn.execute("SELECT t_in, t_out, profitto FROM trade WHERE report_id = %s ORDER BY n",
                            (report_id,)).fetchall()
        m = calcola(rows)
        if rows:
            fase, settings, esportato = conn.execute("SELECT fase, settings, export_time FROM report WHERE id = %s",
                                                     (report_id,)).fetchone()
            m["periodo_dal"], m["periodo_al"] = periodo(settings, m["dal"], m["al"], esportato and esportato.date())
            pipe = impostazioni.ultima(conn, "pipeline") if fase == "is" else None
            if pipe:          # un IS finisce prima dell'OOS, anche se il grafico va oltre
                oos = impostazioni.modello(conn, "pipeline", pipe["versione"]).finestre.oos_dal
                m["periodo_al"] = min(m["periodo_al"], (oos - dt.timedelta(days=1)).isoformat())
        _CACHE[report_id] = m
    return _CACHE[report_id]
