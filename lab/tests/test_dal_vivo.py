"""Il dal vivo contro il backtest (fase 3, lab/dal_vivo.py): stato, finestre, drawdown, ventaglio sui feriali, soglie
nel perimetro."""
import datetime as dt
import random

import pytest
from pydantic import ValidationError

from lab import dal_vivo as dv
from lab.schemi import Destination, StatiDalVivo

SOGLIE = dict(rodaggio_trade=20, finestra_trade=20, avviso_percentile=5, critico_percentile=1,
              drawdown_avviso_percentile=95, drawdown_critico_percentile=99, blocco_trade=5, blocco_sessioni=5)
G0 = dt.date(2025, 1, 6)                                    # un lunedì


def _oos(n=400, seme=1):
    rnd = random.Random(seme)
    giorni = dv._feriali(G0, G0 + dt.timedelta(days=int(n * 1.4)))
    tr = [(f"{giorni[i % len(giorni)].isoformat()}T15:00:00", rnd.choice([60.0, -40.0])) for i in range(n)]
    return sorted(tr), giorni


def _vivo(valori, dal=dt.date(2026, 11, 16)):
    giorni = dv._feriali(dal, dal + dt.timedelta(days=int(len(valori) * 1.5) + 7))
    return [(f"{giorni[i].isoformat()}T15:00:00", x) for i, x in enumerate(valori)], giorni


def _stato(valori, soglie=SOGLIE, seme=7):
    oos, go = _oos()
    vivo, gv = _vivo(valori)
    return dv.confronta(vivo, oos, gv, go, soglie, seme)


def test_stesso_giro_stessi_numeri():
    v = [60.0, -40.0] * 15
    assert _stato(v) == _stato(v)


def test_rodaggio_buona_avviso_critica():
    assert _stato([60.0, -40.0] * 9)["stato"] == "rodaggio"            # 18 trade, sotto i 20
    r = _stato([60.0, -40.0] * 20)
    assert r["stato"] == "buona" and 0 <= r["sana"]["avviso_pct"] < 50 and r["sana"]["critica_pct"] < r["sana"]["avviso_pct"]
    assert r["finestra"]["soglia_critica"] < r["finestra"]["soglia_avviso"] < 0 < r["finestre"][1]["mediana"]
    # gli ultimi 20 trade fra la soglia critica e quella d'avviso, il drawdown sotto le linee: avviso
    ultimi = [-40.0, -40.0, 60.0] * 6 + [-40.0, -40.0]                  # 6 vinti e 14 persi: -200
    a = _stato([60.0, -40.0] * 20 + ultimi)
    assert a["finestra"]["soglia_critica"] < -200 < a["finestra"]["soglia_avviso"]
    assert a["drawdown"]["attuale"] < a["drawdown"]["linea_avviso"] and a["stato"] == "avviso"
    c = _stato([60.0, -40.0] * 20 + [-40.0] * 20)                       # -800 negli ultimi 20
    assert c["finestre"][1]["vivo"] < c["finestra"]["soglia_critica"] and c["stato"] == "critica"


def test_senza_soglie_i_numeri_ci_sono_lo_stato_no():
    r = _stato([60.0, -40.0] * 30, soglie=None)
    assert r["stato"] is None and r["soglie"] is None and "sana" not in r
    assert [f["n"] for f in r["finestre"]] == [10, 20, 30, 50]          # solo le finestre che ci sono
    assert {"p95", "p99", "percentile"} <= set(r["drawdown"]) and "linea_avviso" not in r["drawdown"]


def test_il_drawdown_attuale_rientra_quando_recupera():
    giu = [60.0, -40.0] * 15 + [-40.0] * 12
    su = giu + [60.0] * 12
    a, b = _stato(giu), _stato(su)
    assert a["drawdown"]["attuale"] == 520 and b["drawdown"]["attuale"] == 0   # dal picco dopo l'ultimo +60
    assert b["drawdown"]["massimo"] == 520                              # il massimo resta, lo stato no


def test_il_ventaglio_conta_anche_i_feriali_senza_trade():
    oos, go = _oos()
    dal = dt.date(2026, 11, 16)
    gv = dv._feriali(dal, dal + dt.timedelta(days=27))                # 20 feriali
    vivo = [(f"{gv[i].isoformat()}T15:00:00", 50.0) for i in (0, 5, 10)]
    r = dv.confronta(vivo, oos, gv, go, SOGLIE, 1)
    vg = r["ventaglio"]
    assert len(vg["giorni"]) == len(vg["modello"]) == len(vg["p50"]) == 20
    assert vg["modello"][:6] == [50.0] * 5 + [100.0] and vg["modello"][-1] == 150.0
    assert all(vg["p5"][i] <= vg["p50"][i] <= vg["p95"][i] for i in range(20))
    assert dv._per_giorno([("2025-01-06T10:00:00", 1.0), ("2025-01-06T11:00:00", 2.0)],
                          dv._feriali(G0, G0 + dt.timedelta(days=2))) == [3.0, 0.0, 0.0]


def test_blocchi_e_quantili():
    rnd = random.Random(3)
    p = dv.percorso(rnd, list(range(10)), 12, 5)
    assert len(p) == 12 and all(p[i + 1] == p[i] + 1 for i in range(4))           # il primo blocco è consecutivo
    assert dv.quantile([1.0, 2.0, 3.0, 4.0], 50) == 2.5 and dv.percentile_di([1.0, 2.0, 3.0, 4.0], 2.0) == 50.0
    assert dv.drawdown([10.0, -30.0, 5.0]) == (30.0, 25.0)
    assert dv.riepilogo([10.0, -5.0, 5.0]) == {"trade": 3, "vinti_pct": 66.7, "media": 3.33, "netto": 10.0, "pf": 3.0,
                                               "dd_peggiore": 5.0}


def test_le_soglie_nel_perimetro():
    base = {"cosa": "prop", "t_min": 1.65}
    assert Destination.model_validate(base).stati is None               # i perimetri fino al v6 restano validi
    d = Destination.model_validate(base | {"stati": SOGLIE})
    assert d.stati.finestra_trade == 20
    for sbagliate in ({**SOGLIE, "critico_percentile": 5}, {**SOGLIE, "drawdown_critico_percentile": 90},
                      {k: v for k, v in SOGLIE.items() if k != "blocco_trade"}):
        with pytest.raises(ValidationError):
            StatiDalVivo.model_validate(sbagliate)


def test_i_perimetri_salvati_passano_ancora(conn):
    from lab import impostazioni
    from lab.semina import TRADING_LAB, semina
    if not (TRADING_LAB / "research-engine" / "perimetro.yaml").exists():
        pytest.skip("serve research-engine accanto a backtest-engine")
    semina(conn, TRADING_LAB)
    assert impostazioni.modello(conn, "perimetro").destinazioni["prop"].stati is None
