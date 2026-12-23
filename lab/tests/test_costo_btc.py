"""Il costo dei perpetual (commissione in percentuale): dai prezzi di ogni trade, mai un fisso di ripiego (22/12/2026)."""
import pytest

from lab import dal_vivo, live, modello, robustezza, simulatore, slippage

PCT = 0.05


def sett(commissione=f"Percent {PCT}% of Trade Value per side", slip="0$ per Trade", **altro):
    return {"Symbol Name": "@BTCUSDT", "Point Value": "$1", "Commission": commissione, "Slippage": slip} | altro


def trade(p_in, p_out):
    return {"p_in": p_in, "p_out": p_out}


@pytest.mark.parametrize("p_in,p_out", [(7000.0, 7100.0), (30000.0, 29000.0), (100000.0, 101000.0)])
def test_la_percentuale_sui_due_lati_piu_lo_slippage_una_volta(p_in, p_out):
    atteso = PCT / 100 * (p_in + p_out)
    assert slippage.costo_vero(sett(), 0, trade(p_in, p_out)) == pytest.approx(atteso)
    assert slippage.costo_vero(sett(), 10, trade(p_in, p_out)) == pytest.approx(atteso + 2 * 10 * 0.1)


def test_la_percentuale_del_report_e_non_un_valore_fisso():
    s = sett("Percent 0.1% of Trade Value per side + 2$ per Contract")
    assert slippage.costo_vero(s, 0, trade(1000.0, 3000.0)) == pytest.approx(4.0 + 4.0)
    assert slippage.percentuale(s) == 0.1


def test_niente_doppio_conteggio():
    """Il profitto ha già la %: si aggiunge solo lo slippage che manca."""
    assert slippage.da_aggiungere(sett(), 10)[0] == pytest.approx(2.0)
    con = sett(slip="10 ticks", **{slippage.RIGA_SLIPPAGE: "10 ticks per lato"})
    assert slippage.da_aggiungere(con, 10)[0] == pytest.approx(0.0)
    assert slippage.costo_vero(con, 10, trade(20000.0, 20000.0)) == pytest.approx(22.0)


@pytest.mark.parametrize("programma", [{"comm_micro_rt": 1.0, "comm_rt": {"BTCUSDT": 99.0}, "slippage_incluso": False},
                                       {"comm_micro_rt": 1.5}])
def test_micro_un_decimo_del_profitto_meno_lo_slippage(programma):
    p_in, p_out, ticks = 60000.0, 61000.0, 10
    profitto = (p_out - p_in) - PCT / 100 * (p_in + p_out)                  # come lo scrive il motore
    c_rep, c_mic, avviso, _ = simulatore._costi(sett(), programma, ticks)
    assert (profitto + c_rep) / 10 - c_mic == pytest.approx(profitto / 10 - 0.2)
    assert avviso is None


def test_modello_in_avanti_paga_la_percentuale_sui_suoi_prezzi():
    tr = [{"t_out": "2025-01-02T10:00", "qta": 1, "punti": 1000.0, "p_in": 60000.0, "p_out": 61000.0}]
    [(_, netto)] = dal_vivo._vivo(tr, 1.0, 0.2, False, PCT)
    assert netto == pytest.approx(1000 / 10 - PCT / 100 * 121000 / 10 - 0.2)
    assert dal_vivo._vivo(tr, 1.0, 1.7)[0][1] == pytest.approx(98.3)          # senza %: come prima


def test_robustezza_costi_x2_e_x4_con_un_costo_per_trade():
    lordi, prezzi = [500.0, -200.0, 300.0], [(10000.0, 10500.0), (40000.0, 39800.0), (90000.0, 90300.0)]
    costo = [slippage.costo_vero(sett(), 10, trade(*p)) for p in prezzi]
    d = [g - c for g, c in zip(lordi, costo)]
    x1, x2, x4 = robustezza.costi(d, costo)
    for k, x in ((1, x1), (2, x2), (4, x4)):
        assert x["netto"] == pytest.approx(sum(lordi) - k * sum(costo))
    pesi = [0.5, 2.0, 1.0]                                                    # taglia variabile
    dp = [v * w for v, w in zip(d, pesi)]
    assert robustezza.costi(dp, costo, pesi=pesi)[1]["netto"] == pytest.approx(
        sum((g - 2 * c) * w for g, c, w in zip(lordi, costo, pesi)))
    out = robustezza.controlli([(f"2024-0{i + 1}-01", v) for i, v in enumerate(d)], costo, 1)
    assert out["costo_per_trade"] == pytest.approx(sum(costo) / 3)


def test_spessore_dell_edge_con_il_costo_per_trade():
    e = {"edge_lordo_min_x_costo": 2, "peggiori_12m_min_frazione_anno_medio": 0, "anni_min": 1, "anni_negativi_max": 0}
    costo = [10.0, 40.0]
    ed = live.edge([("2024-01-02", 90.0), ("2024-02-02", 60.0)], costo, e)
    assert ed["lordo_x_costo"]["valore"] == pytest.approx(200 / 50)


@pytest.mark.parametrize("commissione", [None, "boh", "Percent of Trade Value", "No Commission [No Commission]"])
def test_costo_non_riconosciuto_e_un_errore(commissione):
    with pytest.raises(slippage.CostoNonRiconosciuto):
        slippage.del_report(sett(commissione))
    with pytest.raises(slippage.CostoNonRiconosciuto):
        simulatore._costi(sett(commissione), {"comm_micro_rt": 1.0}, 1)


def test_in_percentuale_senza_il_trade_non_si_indovina():
    for t in (None, {"p_in": 100.0, "p_out": None}):
        with pytest.raises(slippage.CostoNonRiconosciuto):
            slippage.costo_vero(sett(), 1, t)


def test_panchina_perpetual_e_mercato_senza_tariffa(monkeypatch):
    monkeypatch.setattr(simulatore, "tick_perimetro", lambda c: (1, lambda s: 10.0))
    tr = [trade(60000.0, 61000.0), trade(20000.0, 20000.0)]
    motore = {"simbolo": "BTCUSDT", "comm_pct": PCT, "comm_lato": 0.0, "tick": 0.1}
    costi, medio, avviso = modello._costi_panchina(None, motore, 1.0, tr)
    assert costi == pytest.approx([PCT / 100 * 121000 / 10 + 0.2, PCT / 100 * 40000 / 10 + 0.2])
    assert medio == pytest.approx(sum(costi) / 2) and avviso is None
    costi, medio, avviso = modello._costi_panchina(None, {"simbolo": "YM"}, 5.0, tr)
    assert costi == [0.0, 0.0] and medio is None and "non riconosciuto" in avviso
