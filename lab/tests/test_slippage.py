"""Lo slippage e la soglia OOS del perimetro (07/12/2026)."""
import pytest

from lab import schemi, slippage, simulatore


def test_lo_slippage_da_aggiungere_ai_report():
    nq = {"Symbol Name": "@NQ", "Point Value": "$20", "Slippage": "0$ per Trade", "Commission": "1.75$ per Contract"}
    assert slippage.da_aggiungere(nq, 1) == (10.0, None)                  # 1 tick per lato: 2 x 0,25 x 20
    assert slippage.da_aggiungere(nq, 0) == (0.0, None)
    lab = nq | {"Slippage nel profitto": "1 ticks per lato"}
    assert slippage.da_aggiungere(lab, 1) == (0.0, None)                  # il report del Lab ce l'ha già
    assert slippage.da_aggiungere(lab, 2) == (10.0, None)                 # solo la differenza
    assert slippage.da_aggiungere(nq | {"Slippage": "1 ticks"}, 1) == (10.0, None)     # MC non lo addebita
    gc = {"Symbol Name": "@GC", "Point Value": "$100", "Commission": "2.3$ per Contract"}
    assert slippage.da_aggiungere(gc, 1) == (20.0, None)
    es = {"Symbol Name": "@ES", "Point Value": "$50", "Commission": "1.75$ per Contract", "Slippage": "12.5$ per Trade"}
    assert slippage.da_aggiungere(es, 1) == (12.5, None)                  # 12,5 $ a trade = mezzo tick per lato
    d, avviso = slippage.da_aggiungere({"Symbol Name": "@ZZ", "Point Value": "$10", "Commission": "1$ per Contract"}, 1)
    assert d == 0 and "sconosciuti" in avviso


def test_lo_slippage_entra_nel_costo_del_micro():
    prop = {"comm_rt": {"MGC": 2.6}, "comm_micro_rt": 1.5}
    sett = {"Symbol Name": "@GC", "Point Value": "$100", "Commission": "12.5$ per Contract", "Slippage": "0$ per Trade"}
    assert simulatore._costi(sett, prop) == (25.0, 1.6, None, 0.0)
    assert simulatore._costi(sett, prop, 1) == (25.0, 3.6, None, 2.0)    # MGC: 1 tick = 1 $ per lato


def _per(**dest):
    corpo = {"orizzonti": {"intraday": {"attivo": True, "cosa": "x", "flat_a_fine_giornata": True,
                                        "misura": "motore"}},
             "mercati": {"NQ": {"dati": True}},
             "destinazioni": {"prop": {"cosa": "x", "errori_standard_min": 2.229} | dest},
             "misura": {"periodo": ["2020-01-01", "2024-12-31"], "idee_al_mese_max": 10}}
    return schemi.Perimetro.model_validate(corpo)


def test_le_versioni_di_prima_restano_valide_e_senza_soglie():
    p = _per()
    assert p.costi.slippage_tick_per_lato == 0
    assert p.check_oos({"errori_standard": -3, "eccesso_pp": -5}, {"eccesso_pp": 4}, "prop") == []


def test_lo_slippage_di_ogni_mercato():
    p = _per()
    corpo = p.model_dump(mode="json")
    corpo["costi"] = {"slippage_tick_per_lato": 1}
    corpo["mercati"] = {"NQ": {"dati": True}, "ES": {"dati": True, "slippage_tick_per_lato": 0.5},
                        "CL": {"dati": True, "slippage_tick_per_lato": 2}, "GC": {"dati": True, "slippage_tick_per_lato": 0}}
    p = schemi.Perimetro.model_validate(corpo)
    assert [p.slippage(s) for s in ("NQ", "ES", "CL", "GC", "YM", "@es")] == [1, 0.5, 2, 0, 1, 0.5]


def test_la_soglia_oos():
    p = _per(oos_errori_standard_min=1.5, oos_quota_eccesso_is_min=0.5)
    IS = {"eccesso_pp": 4.0}
    assert p.check_oos({"errori_standard": 1.8, "eccesso_pp": 2.5}, IS, "prop") == []
    assert p.check_oos({"errori_standard": 1.2, "eccesso_pp": 2.5}, IS, "prop") == [
        "errori standard dell'OOS 1.20 < 1.5"]
    assert "0.5 x quello dell'IS" in p.check_oos({"errori_standard": 1.8, "eccesso_pp": 1.5}, IS, "prop")[0]
    assert "l'IS non ha eccesso" in p.check_oos({"errori_standard": 2, "eccesso_pp": 1}, {"eccesso_pp": -1}, "prop")[0]
    with pytest.raises(ValueError):
        _per(oos_quota_eccesso_is_min=1.5)
