"""Le schede per asset delle idee provate su tutti i mercati (22/12/2026): l'unico posto.

Una scheda dice dove e quando si opera e quanto costa: sessione dei dati, finestra d'ingresso, flat, orologio, punto,
tick, commissione, micro. Si fissa prima e non si ritocca guardando i risultati. Orari nel formato HHMM di
EasyLanguage, chiusura della barra, nell'orologio della scheda (CT, o UTC per BTCUSDT).

Tick e commissioni si leggono da lab/slippage.py, non si ricopiano. Lo slippage non è qui: lo mette il Lab dal
perimetro. Il riscaldamento dipende dalla regola, non dal mercato: sta nel modello (genera.py).

    python3 backtest-engine/asset.py        stampa le schede
"""
from __future__ import annotations

from lab import slippage

CAMPI = ("sessione", "orologio", "inizio", "fine", "flat", "punto", "tick", "comm_lato", "comm_pct")


def _scheda(sim: str, sessione: str, orologio: str, inizio: int, fine: int, flat: int, punto: float) -> dict:
    pct = slippage.COMMISSIONE_IDEE_NUOVE_PCT.get(sim)
    return {"sessione": sessione, "orologio": orologio, "inizio": inizio, "fine": fine, "flat": flat, "punto": punto,
            "tick": slippage.TICK.get(sim),
            "comm_lato": 0.0 if pct is not None else slippage.COMMISSIONE_IDEE_NUOVE_LATO.get(sim),
            "comm_pct": pct or 0.0,
            # MICRO_DI dà None a NQ perché il suo micro è quello di ripiego del simulatore; BTCUSDT non ha micro Lucid
            "micro": "MNQ" if sim == "NQ" else slippage.MICRO_DI.get(sim)}


_CME = "17:00-16:00 CT"
SCHEDE = {
    "ES": _scheda("ES", _CME, "CT", 845, 1430, 1455, 50.0),
    "NQ": _scheda("NQ", _CME, "CT", 845, 1430, 1455, 20.0),
    "CL": _scheda("CL", _CME, "CT", 815, 1300, 1328, 1000.0),
    "GC": _scheda("GC", _CME, "CT", 745, 1200, 1230, 100.0),
    "BTCUSDT": _scheda("BTCUSDT", "24 ore, 7 giorni", "UTC", 15, 2330, 2355, 1.0),
}


class SchedaIncompleta(Exception):
    pass


def scheda(sim: str, schede: dict | None = None) -> dict:
    """La scheda di un asset, completa o niente: un dato che manca non si prende da un altro mercato."""
    s = (SCHEDE if schede is None else schede).get(sim)
    if s is None:
        raise SchedaIncompleta(f"{sim}: non c'è la scheda (asset.py)")
    mancano = [c for c in CAMPI if s.get(c) is None]
    if mancano:
        raise SchedaIncompleta(f"la scheda di {sim} non ha: {', '.join(mancano)}")
    return s


def main() -> None:
    for sim in SCHEDE:
        s = scheda(sim)
        comm = f"{s['comm_pct']:g}% del controvalore" if s["comm_pct"] else f"${s['comm_lato']:g}"
        extra = " · funding escluso" if sim == "BTCUSDT" else ""
        print(f"{sim:8} sessione {s['sessione']} · orologio {s['orologio']} · ingressi {s['inizio']:04d}-{s['fine']:04d}"
              f" · flat {s['flat']:04d} · punto {s['punto']:g} · tick {s['tick']:g} · commissione per lato {comm}"
              f" · micro {s['micro'] or '-'}{extra}")


if __name__ == "__main__":
    main()
