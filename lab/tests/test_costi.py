"""Commissione vera da una parte, slippage del perimetro dall'altra, contato una volta sola (22/12/2026)."""
import datetime as dt

import pytest

import report
from motore import Trade
from lab import esecutore, live, paperlab, report_mc, robustezza, schemi, slippage, simulatore

PUNTO = {"NQ": 20.0, "ES": 50.0, "GC": 100.0, "CL": 1000.0}
TICK_USD = {"NQ": 5.0, "ES": 12.5, "GC": 10.0, "CL": 10.0}
SLIP = {"NQ": 1.0, "ES": 0.5, "GC": 1.0, "CL": 2.0}                 # il perimetro v9
VECCHIA = {"NQ": 7.5, "ES": 15.0, "GC": 12.5, "CL": 7.5}
VERA = {"NQ": 1.75, "ES": 1.75, "GC": 2.30, "CL": 7.5}              # CL: origine sconosciuta, resta


def sett(sim, comm, slip="0$ per Trade", **altro):
    return {"Symbol Name": "@" + sim, "Point Value": "$%g" % PUNTO[sim],
            "Commission": "%g$ per Contract [Fixed %g$ per Contract]" % (comm, comm), "Slippage": slip} | altro


def netto(s, profitto, ticks):
    return profitto - slippage.da_aggiungere(s, ticks)[0]


@pytest.mark.parametrize("sim", list(PUNTO))
@pytest.mark.parametrize("quale", [VECCHIA, VERA])
def test_contratto_intero_commissione_vecchia_e_nuova(sim, quale):
    """Un lordo di 500 $: in tutti e due i casi resta 500 - 2 x vera - slippage del perimetro."""
    lordo, comm = 500.0, quale[sim]
    atteso = lordo - 2 * VERA[sim] - 2 * SLIP[sim] * TICK_USD[sim]
    s = sett(sim, comm)
    assert netto(s, lordo - 2 * comm, SLIP[sim]) == pytest.approx(atteso)
    assert slippage.costo_vero(s, SLIP[sim]) == pytest.approx(lordo - atteso)
    c_rep = simulatore._costi(s, {"comm_micro_rt": 1.0, "slippage_incluso": False}, SLIP[sim])[0]
    assert lordo - 2 * comm + c_rep == pytest.approx(lordo)           # si torna al lordo per passare al micro


def test_es_sotto_il_tick_contenuto_si_corregge_in_giu():
    assert slippage.da_aggiungere(sett("ES", 15.0), 0.5)[0] == pytest.approx(12.5 + 3.5 - 30.0)


@pytest.mark.parametrize("sim,micro,prima,dopo", [("NQ", "MNQ", 2.50, 2.00), ("ES", "MES", 2.75, 2.25),
                                                  ("GC", "MGC", 4.60, 3.60), ("CL", "MCL", 5.50, 5.00)])
def test_micro_versione_vecchia_e_nuova_danno_lo_stesso_costo(sim, micro, prima, dopo):
    vecchio = {"comm_micro_rt": 1.5, "comm_rt": {"MGC": 2.6}}
    nuovo = {"comm_micro_rt": 1.0, "comm_rt": {"MES": 1.0, "MCL": 1.0, "MGC": 1.6, "BTCUSDT": 1.5},
             "slippage_incluso": False}
    for p in (vecchio, nuovo):
        schemi.CommissioniBase.model_validate(p)
        s = sett(sim, VECCHIA[sim])
        assert simulatore._costi(s, p, SLIP[sim])[1] == pytest.approx(dopo)
    assert dopo < prima


def test_btcusdt_non_cambia():
    s = {"Symbol Name": "@BTCUSDT", "Point Value": "$1", "Commission": "Percent 0.05% of Trade Value per side",
         "Slippage": "0$ per Trade"}
    for p in ({"comm_micro_rt": 1.5}, {"comm_micro_rt": 1.0, "comm_rt": {"BTCUSDT": 1.5}, "slippage_incluso": False}):
        c_rep, c_mic, _, _ = simulatore._costi(s, p, 10)
        # la % è già nel profitto: niente fisso da ridare né da ripagare, solo lo slippage del micro
        assert (c_rep, c_mic) == (0.0, pytest.approx(0.2))
    assert slippage.da_aggiungere(s, 10)[0] == pytest.approx(2.0)


def test_report_multicharts_con_2_50_e_1_tick():
    s = sett("NQ", 2.5, "1 ticks")                                    # MC non lo addebita: si aggiunge
    assert netto(s, 500 - 5.0, 1) == pytest.approx(500 - 3.5 - 10)
    assert slippage.costo_vero(s, 1) == pytest.approx(13.5)


def test_no_commission_paga_la_vera():
    s = sett("NQ", 1.75) | {"Commission": "No Commission [No Commission]"}
    assert netto(s, 500.0, 1) == pytest.approx(500 - 3.5 - 10)


def test_commissione_di_origine_sconosciuta_resta_e_lo_dice():
    d, avviso = slippage.da_aggiungere(sett("ES", 11.25), 0.5)
    assert d == pytest.approx(12.5) and "sconosciuta" in avviso
    assert slippage.da_aggiungere(sett("CL", 7.5), 2) == (40.0, None)          # CL: identico a prima


def test_robustezza_x2_raddoppia_commissione_vera_e_slippage():
    s = sett("NQ", 7.5)
    costo = slippage.costo_vero(s, 1)
    x = [netto(s, 100 - 15, 1)]
    due = robustezza.costi(x * 3, costo)[1]
    assert due["netto"] == pytest.approx(3 * (100 - 2 * 13.5))


def _trade():
    t = Trade(1, 1, dt.datetime(2024, 1, 8, 9, 0), 100.0, "L")
    t.t_out, t.p_out, t.nome_out, t.su, t.giu = dt.datetime(2024, 1, 8, 10, 0), 130.0, "X", 30.0, 0.0
    return t


class Vuota:
    pass


@pytest.mark.parametrize("sim", list(PUNTO))
@pytest.mark.parametrize("quale", [VECCHIA, VERA])
@pytest.mark.parametrize("tipo", ["misura", "is", "s1", "oos"])
def test_la_run_conta_una_volta_e_chi_riusa_il_report_non_riaggiunge(sim, quale, tipo, tmp_path, monkeypatch):
    """esecutore -> report -> passaggi seguenti: con il perimetro di quando si è girato non si aggiunge niente."""
    import dati
    t = _trade()
    if tipo == "s1":
        x10 = _trade()
        x10.qta = 10
        monkeypatch.setattr(esecutore, "_gira", lambda st, dal, al, inp, molt=1, **k: ([x10 if molt == 10 else t], {}))
    else:
        perso = _trade()
        perso.t_out, perso.p_out = dt.datetime(2024, 1, 8, 11, 0), 90.0
        trade = [t, perso] if tipo == "misura" else [t]     # la misura vuole un vinto e un perso
        monkeypatch.setattr(esecutore, "_gira", lambda *a, **k: (trade, {}))
    mod = type("M", (), {"Vuota": Vuota, "DEFAULT": {}})
    monkeypatch.setattr(esecutore, "_carica", lambda *a: mod)
    monkeypatch.setattr(dati, "ultimo_giorno", lambda s: dt.date(2025, 3, 1))
    barra = type("B", (), {"t": dt.datetime(2024, 1, 8, 9, 0)})     # un giorno di mercato
    monkeypatch.setattr(dati, "barre", lambda *a, **k: [barra])
    motore = {"classe": "Vuota", "simbolo": sim, "tf": [5], "punto": PUNTO[sim], "comm_lato": quale[sim],
              "tick": slippage.TICK[sim], "riscaldamento": 0}
    req = {"tipo": tipo, "codice": "", "motore": motore, "parametri": {}, "nome": "x", "dal": "2024-01-01",
           "al": "2024-12-31", "s1_giorni": 100, "slippage_tick_per_lato": SLIP[sim]}
    out = esecutore.esegui(req, tmp_path)
    atteso = 30 * PUNTO[sim] - 2 * VERA[sim] - 2 * SLIP[sim] * TICK_USD[sim]
    if tipo == "misura":
        assert out["metriche"]["curva"][0][1] == pytest.approx(atteso, abs=0.01)
        assert out["metriche"]["commissione_per_lato"] == VERA[sim]
        return
    assert out["metriche"]["netto"] == pytest.approx(atteso, abs=0.01)
    for f in out["report"]:
        r = report_mc.leggi((tmp_path / f["nome_file"]).read_bytes())
        q = f["molt"]
        assert r.trade[0].profitto == pytest.approx(atteso * q)
        assert slippage.da_aggiungere(r.settings, SLIP[sim])[0] == pytest.approx(0, abs=1e-9)
        assert slippage.costo_vero(r.settings, SLIP[sim]) == pytest.approx(30 * PUNTO[sim] - atteso)
        # se poi il perimetro cambia, si aggiunge solo la differenza
        assert slippage.da_aggiungere(r.settings, SLIP[sim] + 1)[0] == pytest.approx(2 * TICK_USD[sim])


def test_esegui_py_resta_senza_slippage(tmp_path):
    p = tmp_path / "r.xlsx"
    st = {"simbolo": "NQ", "punto": 20.0, "comm_lato": 7.5, "classe": Vuota}
    report.scrivi(str(p), [_trade()], st, {}, "x", "5 Minutes", dt.date(2024, 1, 8), dt.date(2024, 1, 8))
    s = report_mc.leggi(p.read_bytes()).settings
    assert slippage.RIGA_SLIPPAGE not in s and s["Slippage"] == "0$ per Trade"
