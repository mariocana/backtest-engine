"""I costi di un trade, in un solo punto (07/12/2026 lo slippage, 22/12/2026 la commissione vera).

Regola: commissione vera da una parte, slippage solo dal perimetro (N tick per lato su ogni trade, uguale per stop,
mercato e limite: Perimetro.slippage), contato una volta sola in ogni passaggio. Nessun altro modulo ha tabelle di
commissioni: chiedono qui.

Cosa c'è già in un costo, in quest'ordine:
- il report scritto dal Lab lo dice: riga `Slippage nel profitto` di Settings ("1 ticks per lato"), e la riga
  Commission è la commissione vera;
- la convenzione di prima, "$2,50 + 1 tick" tutto nella commissione (NQ 7,50, ES 15, GC 12,50 per lato);
- i report MultiCharts con commissione $2,50 e `Slippage: N ticks`: MC ne addebita circa il 3% (30/09/2026), quindi
  dentro non c'è slippage;
- una commissione di cui non si conosce l'origine (ES 11,25) resta com'è, e si aggiunge tutto lo slippage;
- CL $7,50 per lato: origine sconosciuta, resta com'è;
- la commissione in percentuale (i perpetual, "Percent 0.05% of Trade Value per side"): è già nel profitto e il suo
  costo in dollari dipende dai prezzi del trade (lato d'ingresso e d'uscita). Non ha un valore fisso di ripiego.

Un costo che non si legge dal report ferma il conto (CostoNonRiconosciuto): mai la commissione di un altro mercato.

Sui micro vale lo stesso: nelle versioni di prop_eval e commissioni_base senza `slippage_incluso: false` il costo
a giro è "commissione + 1 tick", e il tick si toglie.

Si applica quando il Lab valuta o scrive un report, in dollari: i report già salvati restano come sono (append-only)
e la replica in MultiCharts confronta i punti.
"""
from __future__ import annotations

import re

# la dimensione del tick del contratto intero; il valore del punto viene dal report ("Point Value") o dal motore
TICK = {"NQ": 0.25, "ES": 0.25, "YM": 1.0, "RTY": 0.1, "GC": 0.1, "CL": 0.01, "EC": 0.00005, "BTC": 5.0,
        "BTCUSDT": 0.1}    # BTCUSDT: il perpetual di Binance (15/12/2026), 1 contratto = 1 BTC


# la commissione vera di Lucid per lato, contratto intero (multicharts 06178bb, mc/docs/lucid_strumenti.md).
# CL non c'è: i suoi $7,50 restano come sono
COMMISSIONE_VERA_LATO = {"NQ": 1.75, "ES": 1.75, "GC": 2.30}
# le idee scritte da qui in poi (schede di asset.py, 22/12/2026): per CL il listino Lucid ($2,00 per lato); i codici e i
# report con $7,50 restano come sono, per questo CL non entra nella tabella qui sopra. BTCUSDT: % del controvalore
COMMISSIONE_IDEE_NUOVE_LATO = {**COMMISSIONE_VERA_LATO, "CL": 2.00}
COMMISSIONE_IDEE_NUOVE_PCT = {"BTCUSDT": 0.05}
# i costi di prima con dentro lo slippage: $2,50 di commissione + 1 tick per lato
COMMISSIONE_CON_SLIPPAGE_LATO = {"NQ": 7.5, "ES": 15.0, "GC": 12.5}
TICK_PRIMA = 1.0
COMMISSIONE_MC_LATO = 2.5        # MultiCharts: $2,50 + "1 ticks", che MC non addebita davvero
RIGA_SLIPPAGE = "Slippage nel profitto"     # riga di Settings dei report scritti dal Lab

MICRO_DI = {"NQ": None, "ES": "MES", "YM": "MYM", "RTY": "M2K", "GC": "MGC", "CL": "MCL", "EC": "M6E",
            "BTC": "MBT"}
# 1 tick del micro in dollari, per togliere il tick dai costi a giro di prima ("commissione + 1 tick")
TICK_MICRO_USD = {"MNQ": 0.5, "MES": 1.25, "MYM": 0.5, "M2K": 0.5, "MGC": 1.0, "MCL": 1.0, "M6E": 0.625, "MBT": 0.5}


class CostoNonRiconosciuto(ValueError):
    """Il report non dice un costo che si possa contare."""


def percentuale(settings: dict) -> float | None:
    """La commissione in % del controvalore per lato scritta nel report ('Percent 0.05% of ...'); None se non lo è."""
    s = str(settings.get("Commission") or "").strip()
    if not s.lower().startswith("percent"):
        return None
    m = re.match(r"percent\s+(\d+(?:[.,]\d+)?)\s*%", s, re.I)
    if not m:
        raise CostoNonRiconosciuto(f"commissione in percentuale non letta dal report ({s!r})")
    return float(m.group(1).replace(",", "."))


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


def commissione_del_report(settings: dict) -> float | None:
    """La commissione per lato scritta in Settings ('7.5$ per contract ...'); None se è in % o non c'è."""
    m = re.search(r"([\d.]+)\s*\$", str(settings.get("Commission") or ""))
    return float(m.group(1)) if m else None


def commissione_vera(sim: str, comm_lato: float) -> float:
    """La commissione vera per lato di un costo del contratto intero (`comm_lato` di un codice o di un report): la
    converte solo se è la convenzione di prima con lo slippage dentro; se no resta com'è."""
    sim = sim.lstrip("@").upper()
    if sim in COMMISSIONE_VERA_LATO and comm_lato == COMMISSIONE_CON_SLIPPAGE_LATO[sim]:
        return COMMISSIONE_VERA_LATO[sim]
    return comm_lato


def _punto(settings: dict) -> float | None:
    m = re.search(r"[\d.]+", str(settings.get("Point Value") or "").replace(",", ""))
    return float(m.group(0)) if m else None


def _slippage_dentro(settings: dict, tick_usd: float | None) -> tuple[float, str | None]:
    """I dollari di slippage (un contratto, entrata e uscita) che il report ha nel profitto FUORI dalla commissione."""
    nostro = str(settings.get(RIGA_SLIPPAGE) or "").strip()
    s = nostro or str(settings.get("Slippage") or "").strip()
    if not s:
        return 0.0, None
    if m := re.match(r"^([\d.]+)\s*ticks?\b", s, re.I):
        # "N ticks" di MultiCharts non è addebitato: conta solo la riga del Lab
        return (2 * float(m.group(1)) * tick_usd if nostro and tick_usd else 0.0), None
    if m := re.match(r"^([\d.]+)\s*\$\s*per\s*trade", s, re.I):         # dollari per trade, entrata e uscita
        return float(m.group(1)), None
    return 0.0, f"slippage del report non letto ({s!r}): lo conto zero"


def del_report(settings: dict) -> dict:
    """I costi di un contratto intero in un report, andata e ritorno, in dollari:
    `commissione` scritta nel report, `vera`, `slippage` nel profitto fuori dalla commissione, `dentro` (tutto quello
    che il profitto ha già pagato), `avviso`. Con la commissione in percentuale `pct` è la % per lato e gli importi
    hanno solo la parte fissa (e lo slippage): la percentuale dipende dai prezzi (costo_vero con il trade)."""
    sim = simbolo(settings)
    comm = commissione_del_report(settings)
    avvisi = []
    pct = percentuale(settings)
    senza = str(settings.get("Commission") or "").strip().lower().startswith("no commission")
    if pct is not None:                                   # "Percent x% ... [+ y$ per Contract]": y è la parte fissa
        comm = vera = comm or 0.0
    elif senza and sim in COMMISSIONE_VERA_LATO:         # nel profitto non c'è niente: si aggiunge la vera
        comm, vera = 0.0, COMMISSIONE_VERA_LATO[sim]
    elif comm is None:
        raise CostoNonRiconosciuto(f"{sim or 'simbolo sconosciuto'}: commissione non letta dal report "
                                   f"({settings.get('Commission')!r})")
    else:
        vera = commissione_vera(sim, comm)
    tick, punto = TICK.get(sim), _punto(settings)
    tick_usd = tick * punto if tick and punto else None
    slip, avv = _slippage_dentro(settings, tick_usd)
    if avv:
        avvisi.append(avv)
    slippage_mc = re.match(r"^[\d.]+\s*ticks?\b", str(settings.get("Slippage") or "").strip(), re.I)
    if sim in COMMISSIONE_VERA_LATO and not senza and vera == comm and not settings.get(RIGA_SLIPPAGE) and pct is None:
        if comm == COMMISSIONE_MC_LATO and slippage_mc:
            vera = COMMISSIONE_VERA_LATO[sim]
        elif comm != COMMISSIONE_VERA_LATO[sim]:
            avvisi.append(f"{sim}: ${comm:g} per lato di origine sconosciuta: resta com'è e si aggiunge tutto lo "
                          "slippage del perimetro")
    return {"commissione": 2 * comm, "vera": 2 * vera, "slippage": slip, "dentro": 2 * comm + slip,
            "pct": pct, "avviso": "; ".join(avvisi) or None}


def del_perimetro(settings: dict, ticks: float) -> tuple[float, str | None]:
    """I dollari dello slippage del perimetro per un contratto intero del report, entrata e uscita."""
    if not ticks:
        return 0.0, None
    sim = simbolo(settings)
    tick, punto = TICK.get(sim), _punto(settings)
    if tick is None or punto is None:
        return 0.0, f"{sim or '?'}: tick o valore del punto sconosciuti, slippage non contato"
    return per_trade(ticks, tick, punto), None


def da_aggiungere(settings: dict, ticks: float, qta: float = 1) -> tuple[float, str | None]:
    """(dollari da togliere a ogni trade di 1 contratto intero del report, avviso) per arrivare a commissione vera +
    slippage del perimetro. È la differenza con quello che il report ha già: può essere negativa (il costo di prima
    era più alto di quello giusto). Con `qta` (la quantità di un trade a taglia variabile) si scala con lei."""
    r = del_report(settings)
    slip, avv = del_perimetro(settings, ticks)
    avvisi = "; ".join(x for x in (r["avviso"], avv) if x) or None
    return (slip + r["vera"] - r["dentro"]) * qta, avvisi


def commissione_percentuale(pct: float, trade: dict, punto: float) -> float:
    """La percentuale sul controvalore dei due lati (prezzo d'ingresso e d'uscita) di 1 unità di quantità, come
    motore.Trade.dollari. Con le gambe parziali il report ha il prezzo medio d'ingresso e l'ultimo d'uscita: è
    un'approssimazione (il profitto invece ha già la commissione di ogni eseguito)."""
    if trade.get("p_in") is None or trade.get("p_out") is None:
        raise CostoNonRiconosciuto("commissione in percentuale: il trade non ha i due prezzi")
    return pct / 100 * (trade["p_in"] + trade["p_out"]) * punto


def costo_vero(settings: dict, ticks: float, trade: dict | None = None) -> float:
    """Il costo intero di un trade di 1 contratto: commissione vera + slippage del perimetro. Con la commissione in
    percentuale serve il trade (p_in, p_out)."""
    r = del_report(settings)
    costo = r["vera"] + del_perimetro(settings, ticks)[0]
    if r["pct"] is None:
        return costo
    punto = _punto(settings)
    if trade is None or punto is None:
        raise CostoNonRiconosciuto("commissione in percentuale: servono il trade e il valore del punto")
    return costo + commissione_percentuale(r["pct"], trade, punto)


def micro_del_programma(prop: dict, sim: str) -> tuple[float, str | None]:
    """(commissione vera a giro di 1 micro, avviso) da un programma di prop_eval o da commissioni_base. Senza
    slippage: quello del perimetro si aggiunge a parte. `slippage_incluso` assente: la versione è di quando il costo
    era "commissione + 1 tick". BTCUSDT non è un micro di Lucid: il suo costo resta quello scritto."""
    micro = MICRO_DI.get(sim)
    chiave = "BTCUSDT" if sim == "BTCUSDT" else micro
    prima = prop.get("slippage_incluso", True)
    avviso = None
    if chiave and chiave in (prop.get("comm_rt") or {}):
        v, tick = prop["comm_rt"][chiave], TICK_MICRO_USD.get(chiave, 0.0)
    else:
        v, tick = prop["comm_micro_rt"], TICK_MICRO_USD["MNQ"]
        if micro:
            avviso = f"{sim}: il costo di {micro} non è in prop_eval, uso quello di MNQ"
        elif sim not in ("NQ", ""):
            avviso = f"{sim}: micro sconosciuto, uso il costo di MNQ"
        if sim == "BTCUSDT":
            tick = 0.0
    if v is not None and prima and sim != "BTCUSDT":
        v = round(max(0.0, v - tick), 4)
    if avviso:
        avviso += f" (${v:g})"
    return v, avviso
