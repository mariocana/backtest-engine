"""Il Performance Report .xlsx di MultiCharts: Settings e List of Trades.

Legge come mc_report.trade() e check_report.leggi() (lab/giudici), senza dipendere da loro:
il servizio su Railway non ha il repo multicharts.

- Settings: coppie nome/valore (input della strategia, commissione, Bar Magnifier, Export Time...).
- List of Trades: due righe per trade. Profitto, run-up e drawdown stanno sulla riga d'ingresso
  ("riga di uscita: il P&L sta sull'ingresso", check_report.py).
- Export Time: un numero seriale di Excel nell'ora del PC che ha esportato (il VPS è a Chicago);
  il fuso è ignoto, come in lab.data_report().
"""
from __future__ import annotations

import datetime as dt
import io
from dataclasses import dataclass, field

import openpyxl


class ReportInvalido(Exception):
    pass


@dataclass
class TradeMC:
    n: int
    lato: int
    qta: float                   # frazionaria per le strategie a taglia variabile (BTC)
    t_in: dt.datetime
    p_in: float
    segnale_in: str | None
    profitto: float
    run_up: float | None = None
    drawdown: float | None = None
    t_out: dt.datetime | None = None
    p_out: float | None = None
    segnale_out: str | None = None


@dataclass
class ReportMC:
    settings: dict[str, str] = field(default_factory=dict)
    trade: list[TradeMC] = field(default_factory=list)
    export_time: dt.datetime | None = None

    @property
    def netto(self) -> float:
        return round(sum(t.profitto for t in self.trade), 2)

    @property
    def fonte(self) -> str:
        """'motore' se l'ha scritto backtest-engine (riga Fonte), come lab.fonte_report()."""
        return "motore" if "motore" in self.settings.get("Fonte", "") else "mc"


def _quando(d, t) -> dt.datetime | None:
    if isinstance(d, dt.datetime) and isinstance(t, (dt.datetime, dt.time)):
        return dt.datetime.combine(d.date(), t if isinstance(t, dt.time) else t.time())
    return d if isinstance(d, dt.datetime) else None


def _seriale(v) -> dt.datetime | None:
    if isinstance(v, dt.datetime):
        return v
    try:
        return dt.datetime(1899, 12, 30) + dt.timedelta(days=float(v))
    except (TypeError, ValueError):
        return None


def _num(v) -> float | None:
    try:
        return None if v is None or v == "" else float(v)
    except (TypeError, ValueError):
        return None


def _qta(v: float | None) -> float:
    """I contratti: un intero come sempre (1, 2, 10: resta int), frazionari solo se il report li ha (taglia variabile)."""
    if not v:
        return 1
    return int(v) if v == int(v) else v


def leggi(dati: bytes) -> ReportMC:
    try:
        wb = openpyxl.load_workbook(io.BytesIO(dati), read_only=True, data_only=True)
    except Exception as e:                                   # noqa: BLE001 - qualunque file non xlsx
        raise ReportInvalido(f"non è un file .xlsx leggibile: {type(e).__name__}") from None
    try:
        out = ReportMC()
        if "Settings" in wb.sheetnames:
            for r in wb["Settings"].iter_rows(values_only=True):
                if r and len(r) >= 2 and r[0] is not None and r[1] is not None:
                    k = str(r[0]).strip()
                    if k == "Export Time":
                        out.export_time = _seriale(r[1])
                    out.settings[k] = str(r[1]).strip()
        if "List of Trades" not in wb.sheetnames:
            raise ReportInvalido('nessun foglio "List of Trades": non è un report di MultiCharts')
        righe = list(wb["List of Trades"].iter_rows(values_only=True))
        hdr = next((i for i, r in enumerate(righe[:10]) if r and "Profit ($)" in r and "Type" in r), None)
        if hdr is None:
            raise ReportInvalido('List of Trades senza le colonne "Type" e "Profit ($)"')
        col = {c: j for j, c in enumerate(righe[hdr]) if c}
        mancano = {"Type", "Signal", "Date", "Time", "Price", "Contracts"} - col.keys()
        if mancano:
            raise ReportInvalido(f"List of Trades senza le colonne {sorted(mancano)}")
        g = lambda r, k: r[col[k]] if k in col and col[k] < len(r) else None
        aperto = None
        for r in righe[hdr + 1:]:
            if not r or g(r, "Type") is None:
                continue
            tipo = str(g(r, "Type"))
            quando = _quando(g(r, "Date"), g(r, "Time"))
            if tipo.startswith("Entry"):
                if aperto is not None:
                    raise ReportInvalido(f"trade {aperto.n}: un ingresso senza uscita")
                prof = _num(g(r, "Profit ($)"))
                if quando is None or prof is None:
                    raise ReportInvalido(f"riga d'ingresso senza data o profitto: {r[:9]}")
                aperto = TradeMC(n=len(out.trade) + 1, lato=1 if "Long" in tipo else -1,
                                 qta=_qta(_num(g(r, "Contracts"))), t_in=quando, p_in=float(g(r, "Price")),
                                 segnale_in=g(r, "Signal"), profitto=prof,
                                 run_up=_num(g(r, "Run-up ($)")), drawdown=_num(g(r, "Drawdown ($)")))
            elif tipo.startswith("Exit") and aperto is not None:
                aperto.t_out, aperto.p_out, aperto.segnale_out = quando, _num(g(r, "Price")), g(r, "Signal")
                out.trade.append(aperto)
                aperto = None
        if aperto is not None:                               # posizione aperta a fine report
            out.trade.append(aperto)
        return out
    finally:
        wb.close()
