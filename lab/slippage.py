"""Lo slippage del perimetro (07/12/2026): N tick per lato su ogni trade, uguale per stop, mercato e limite. N è
del simbolo (`mercati.<SIMBOLO>.slippage_tick_per_lato`, se no `costi.slippage_tick_per_lato`: Perimetro.slippage).

Si toglie quando il Lab valuta (la misura della ricerca, la soglia OOS e i costi della prova d'ingresso e del
simulatore), in dollari: i report restano come sono (append-only) e la replica in MultiCharts confronta i punti.
Uguale per ogni tipo di ordine perché i trade dei report non dicono che ordine li ha aperti o chiusi, e perché è
come lo Slippage di MultiCharts; sui limite copre il fill "al tocco" del backtest, che dal vivo non è garantito.

Un report di MultiCharts che ha già uno Slippage nel foglio Settings ("1 ticks") lo ha già nel profitto: si
aggiunge solo la differenza, contando i tick del report come tick per lato.
"""
from __future__ import annotations

import re

# la dimensione del tick del contratto intero; il valore del punto viene dal report ("Point Value") o dal motore
TICK = {"NQ": 0.25, "ES": 0.25, "YM": 1.0, "RTY": 0.1, "GC": 0.1, "CL": 0.01, "EC": 0.00005, "BTC": 5.0,
        "BTCUSDT": 0.1}    # BTCUSDT: il perpetual di Binance (15/12/2026), 1 contratto = 1 BTC


def taglia_variabile(settings: dict) -> bool:
    """Il report dice che la quantità di ogni trade la decide la strategia (riga `Taglia: variabile` di Settings,
    scritta dal motore per le strategie con `taglia_variabile = True`)."""
    return str(settings.get("Taglia") or "").strip().lower().startswith("variabile")


def peso(settings: dict, qta) -> float:
    """Per quanto si moltiplica un valore PER CONTRATTO per averlo del trade: 1 per i report di sempre (il Lab
    ragiona per contratto: profitto / qta, meno lo slippage di un contratto), la quantità del trade se la taglia è
    variabile (un trade da 0,05 BTC vale 0,05 BTC di profitto, di commissioni e di slippage, non 1 BTC)."""
    return float(qta or 1) if taglia_variabile(settings) else 1.0


def simbolo(settings: dict) -> str:
    """Il simbolo del report ("@NQ" -> "NQ")."""
    return str(settings.get("Symbol Name") or "").lstrip("@").upper()


def per_trade(ticks: float, tick: float, punto: float, qta: float = 1) -> float:
    """I dollari di slippage di un trade: entrata e uscita."""
    return 2 * ticks * tick * punto * qta


def _nel_report(settings: dict, tick_usd: float) -> tuple[float, str | None]:
    """I tick per lato che il report ha già nel profitto (dal foglio Settings)."""
    s = str(settings.get("Slippage") or "").strip()
    if not s:
        return 0.0, None
    if m := re.match(r"^([\d.]+)\s*ticks?\b", s, re.I):
        return float(m.group(1)), None
    if m := re.match(r"^([\d.]+)\s*\$\s*per\s*trade", s, re.I):         # dollari per trade, entrata e uscita
        return float(m.group(1)) / (2 * tick_usd) if tick_usd else 0.0, None
    return 0.0, f"slippage del report non letto ({s!r}): lo conto zero"


def da_aggiungere(settings: dict, ticks: float, qta: float = 1) -> tuple[float, str | None]:
    """(dollari di slippage da togliere a ogni trade di 1 contratto intero del report, avviso). Con `qta` (la
    quantità di un trade a taglia variabile) i dollari di quel trade: per_trade lo scala con la quantità."""
    if not ticks:
        return 0.0, None
    sim = simbolo(settings)
    tick = TICK.get(sim)
    m = re.search(r"[\d.]+", str(settings.get("Point Value") or "").replace(",", ""))
    if tick is None or m is None:
        return 0.0, f"{sim or '?'}: tick o valore del punto sconosciuti, slippage non contato"
    tick_usd = tick * float(m.group(0))
    gia, avviso = _nel_report(settings, tick_usd)
    return per_trade(max(0.0, ticks - gia), tick, float(m.group(0)), qta), avviso
