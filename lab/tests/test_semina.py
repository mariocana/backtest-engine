"""I valori seminati sono quelli che i giudici di oggi usano davvero: si confrontano col codice dei giudici
(lab/giudici/, gli originali dal 30/11/2026) e con i file di lab/semi/."""
import importlib.util
import sys

import pytest

from lab.semina import SEMI, SOGLIE_PROP, TRADING_LAB, leggi_prop_eval, leggi_prop_funded

GIUDICI = SEMI.parent / "giudici"


@pytest.fixture(scope="module")
def mc():
    sys.path.insert(0, str(GIUDICI))
    mods = {}
    for nome in ("check_report", "prop_sim", "gate_marginale", "audit_stress", "funded_sim"):
        spec = importlib.util.spec_from_file_location(f"_mc_{nome}", GIUDICI / f"{nome}.py")
        m = importlib.util.module_from_spec(spec)
        sys.modules.setdefault(nome, m)
        spec.loader.exec_module(m)
        mods[nome] = m
    mods["prop_sim"].PROP_FILE = str(SEMI / "prop_firms.ini")      # i giudici leggono l'ini accanto a sé
    mods["funded_sim"].QUI = str(SEMI)
    yield mods
    sys.path.remove(str(GIUDICI))


def _criterio(mc, fase, i, **m):
    nome, f, _ = mc["check_report"].FASI[fase][1][i]
    return f(m, {"dd_is": m.get("dd_is")})


def test_gate_is_come_check_report(mc):
    g = SOGLIE_PROP["gate_is"]
    assert _criterio(mc, 2, 0, t=g["t_min"]) and not _criterio(mc, 2, 0, t=g["t_min"] - 1e-9)
    assert _criterio(mc, 2, 1, wr=g["wr_min"]) and not _criterio(mc, 2, 1, wr=g["wr_min"] - 1e-9)
    assert _criterio(mc, 2, 2, rr=g["rr_min"]) and not _criterio(mc, 2, 2, rr=g["rr_min"] - 1e-9)
    assert _criterio(mc, 2, 2, rr=g["rr_max"]) and not _criterio(mc, 2, 2, rr=g["rr_max"] + 1e-9)
    assert len(mc["check_report"].FASI[2][1]) == 3                    # nessun criterio in più


def test_gate_oos_come_check_report(mc):
    g = SOGLIE_PROP["gate_oos"]
    assert _criterio(mc, 3, 0, t=g["t_min"]) and not _criterio(mc, 3, 0, t=g["t_min"] - 1e-9)
    assert _criterio(mc, 3, 1, wr=g["wr_min"]) and not _criterio(mc, 3, 1, wr=g["wr_min"] - 1e-9)
    assert _criterio(mc, 3, 2, rr=g["rr_max"]) and not _criterio(mc, 3, 2, rr=g["rr_max"] + 1e-9)
    assert _criterio(mc, 3, 3, dd=1500, dd_is=1000) and not _criterio(mc, 3, 3, dd=1501, dd_is=1000)
    assert len(mc["check_report"].FASI[3][1]) == 4


def test_via_b_e_finestre_come_lab_ed_esegui():
    # lab.py (tolto il 30/11/2026) aveva VIA_B_MIN_T = 0.5 e VIA_B_PEGGIORE = 500.0
    assert (SOGLIE_PROP["via_b"]["t_min"], SOGLIE_PROP["via_b"]["trade_peggiore_per_micro_max"]) == (0.5, 500.0)
    import esegui
    f = SOGLIE_PROP["finestre"]
    assert (str(esegui.IS[0]), str(esegui.IS[1]), str(esegui.OOS_DAL)) == (f["is_dal"], f["is_al"], f["oos_dal"])
    assert "timedelta(days=100)" in (TRADING_LAB / "backtest-engine" / "esegui.py").read_text()


def test_gate_marginale_come_il_codice(mc):
    gm, g = mc["gate_marginale"], SOGLIE_PROP["gate_marginale"]
    assert (gm.SOGLIA_IID, gm.N_SIM, gm.SEED) == (g["delta_iid_min_pp"], g["n_sim"], g["seed"])
    assert mc["prop_sim"].PROP_DEFAULT == g["prop"]


def test_prop_eval_come_leggi_prop(mc):
    vecchio = mc["prop_sim"].leggi_prop()
    nuovo = leggi_prop_eval(SEMI / "prop_firms.ini")["programmi"]
    assert vecchio.keys() == nuovo.keys()
    for k, p in vecchio.items():
        n = nuovo[k]
        for campo in ("nome", "conto", "target", "mll", "trailing", "lock_sopra_conto", "costo_tentativo",
                      "attivazione", "comm_micro_rt", "automazione", "dll_tipo", "fonte"):
            assert p[campo] == n[campo], (k, campo)
        assert p["dll"] == (n["dll"] or 0.0) and p["consistency"] == (n["consistency"] or 0.0)
        assert (p["giorni_max"], p["min_giorni"], p["target_fase2"]) == (n["giorni_max"], n["min_giorni"], n["target_fase2"])
        assert p["max_micro"] == (None if n["max_micro"] is None else float(n["max_micro"]))
        assert p["comm"] == n["comm_rt"]
        assert p["verificato"] == (n["verificato"] or "none")


def test_prop_funded_come_regole(mc):
    for sezione, n in leggi_prop_funded(SEMI / "prop_funded.ini")["programmi"].items():
        vecchio = mc["funded_sim"].regole(sezione)
        for k, v in vecchio.items():
            assert v == n[k], (sezione, k)
