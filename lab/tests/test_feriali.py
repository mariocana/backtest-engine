"""I simulatori prop contano i feriali, anche senza trade: la scadenza di una prop è di calendario.

Apex: 30 giorni consecutivi dall'acquisto, weekend e festività comprese (circa 21 feriali). Prima
dell'8/12/2026 i simulatori pescavano solo fra i giorni con trade: una strategia che opera un giorno su tre
aveva tre volte il tempo vero.
"""
import datetime as dt
import importlib.util
import random
from pathlib import Path

import pytest

from lab import archivio
from lab.giudice import GIUDICI
from lab.semina import TRADING_LAB


def _prop_sim():
    """Una copia di prop_sim tutta per questi test: usa_prop cambia variabili del modulo."""
    spec = importlib.util.spec_from_file_location("prop_sim_test_feriali", GIUDICI / "prop_sim.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _apex(ps, giorni_max=21):
    ps.usa_prop(dict(sezione="test", nome="test 50k EOD", conto=50000.0, target=3000.0, mll=2000.0, trailing="eod",
                     lock_sopra_conto=100.0, dll=0.0, consistency=0.0, giorni_max=giorni_max, costo_tentativo=100.0,
                     attivazione=0.0, comm_micro_rt=0.0, max_micro=None, comm={}, automazione="no",
                     dll_tipo="soft", min_giorni=0, target_fase2=0.0))


def test_feriali_riempie_i_giorni_senza_trade():
    ps = _prop_sim()
    dom, lun, gio = dt.date(2026, 12, 6), dt.date(2026, 12, 7), dt.date(2026, 12, 10)
    assert ps.feriali([]) == []
    assert ps.feriali([gio, lun]) == [lun, lun + dt.timedelta(1), lun + dt.timedelta(2), gio]
    # la sessione della domenica sera resta: è un giorno con trade
    assert ps.feriali([dom, gio]) == [dom, lun, lun + dt.timedelta(1), lun + dt.timedelta(2), gio]
    # un weekend in mezzo non entra
    assert ps.feriali([dt.date(2026, 12, 11), dt.date(2026, 12, 14)]) == [dt.date(2026, 12, 11), dt.date(2026, 12, 14)]


def test_una_strategia_rara_scade_su_un_conto_con_scadenza():
    """+$200 un feriale su tre: in 21 giorni con trade passa, in 21 feriali no."""
    ps = _prop_sim()
    _apex(ps)
    d, con_trade = dt.date(2025, 1, 6), {}
    while len(con_trade) < 200:
        if d.weekday() < 5 and (d - dt.date(2025, 1, 6)).days % 3 == 0:
            con_trade[d] = [ps.Trade(200.0, 0.0)]
        d += dt.timedelta(1)
    solo_trade = [con_trade[x] for x in sorted(con_trade)]
    feriali = [con_trade.get(x, []) for x in ps.feriali(con_trade)]
    assert len(feriali) > 2.5 * len(solo_trade)

    assert ps.tentativo(solo_trade, 1, 21) == ("pass", 15)             # com'era: 15 giorni di trade
    assert ps.tentativo(feriali, 1, 21) == ("aperto", 21)              # 21 feriali: 7 trade, $1.400
    prima, _ = ps.sim_iid([(None, g) for g in solo_trade], 1, 2000, 21, random.Random(1))
    esiti, _ = ps.sim_iid([(None, g) for g in feriali], 1, 2000, 21, random.Random(1))
    assert prima["pass"] == 2000
    assert esiti["pass"] < 20 and esiti["aperto"] > 1980       # passa solo pescando per caso 15 giorni con trade
    esiti, _ = ps.sim_contiguo([(None, g) for g in feriali], 1, 21)
    assert esiti["pass"] == 0
    # più size: ci arriva anche nei feriali
    assert ps.tentativo(feriali, 3, 21)[0] == "pass"


@pytest.mark.skipif(not archivio.disponibile(), reason="servono i report di multicharts/strategies (sul disco o nel Lab)")
def test_per_giorno_da_tutti_i_feriali(tmp_path):
    ps = _prop_sim()
    rel = Path("strategies/OvernightBiasORB/reports/OBO_S5_OOS_2025-2026.xlsx")
    f = archivio.su_disco(TRADING_LAB / "multicharts" / rel, tmp_path)
    _cfg, giorni = ps.per_giorno(str(f), 1.5)
    date = [d for d, _ in giorni]
    assert date == sorted(date)
    feriali = sum(1 for i in range((date[-1] - date[0]).days + 1) if (date[0] + dt.timedelta(i)).weekday() < 5)
    weekend = sum(1 for d in date if d.weekday() >= 5)
    assert len(date) == feriali + weekend                               # nessun feriale manca
    vuoti = sum(1 for _, t in giorni if not t)
    assert vuoti > len(date) / 2                                        # opera circa un feriale su tre
    assert all(t for d, t in giorni if d.weekday() >= 5)                # i weekend ci sono solo se hanno trade
