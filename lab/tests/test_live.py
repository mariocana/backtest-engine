"""La fase 7 (09/12/2026): verifica_live non bozza, la prova d'ingresso live contro il portafoglio, il portafoglio live
come impostazione versionata con il blocco morbido."""
import pytest

from lab import impostazioni, ingressi, live
from lab.impostazioni import Invalida, SenzaProva
from lab.strategie import Doppione, Rifiutata
from lab.tests.test_ingressi import lab, serve_archivio, stati  # noqa: F401  (fixture e salto senza i report)

pytestmark = serve_archivio

VERIFICA = {
    "bozza": False,
    "rischio": {"conto_min": 100000, "dd_stop_programma_pct": 15, "dd_book_p95_12m_max_pct": 7.5,
                "trade_peggiore_max_pct": 0.5, "giorno_peggiore_book_max_pct": 1.5, "costi_fissi_max_pct_anno": 2},
    "edge": {"edge_lordo_min_x_costo": 4, "peggiori_12m_min_frazione_anno_medio": -0.5, "anni_negativi_max": 1,
             "anni_min": 5},
    "dal_vivo": {"destinazione": "prop", "stati_ammessi": ["buona"]},
    "forward": {"trade_min": 30, "mesi_min": 3, "replica_trade_min_pct": 90, "replica_net_tolleranza_pct": 10},
    "scalini": {"frazioni": [1 / 3, 2 / 3, 1.0], "trade_per_scalino": 30},
}


def test_conti_puri():
    datati = [(f"{2020 + i // 24}-{1 + (i // 2) % 12:02d}-10T10:00", v) for i, v in enumerate([300.0, -100.0] * 60)]
    e = live.edge(datati, 25.0, VERIFICA["edge"])
    buchi = live.edge([("2020-01-10T10:00", 100.0), ("2021-06-10T10:00", -50.0)], 25.0, VERIFICA["edge"])
    assert buchi["peggiori_12m"]["valore"] == -50.0     # i mesi senza trade contano: 18 mesi di calendario, non 2
    assert e["lordo_x_costo"]["valore"] == pytest.approx((100 + 25) / 25) and e["lordo_x_costo"]["passa"]
    assert e["anni"]["valore"] == 5 and e["anni_negativi"]["valore"] == 0 and e["peggiori_12m"]["passa"]
    cal, gg = live.giorni({"a": [("2025-01-06T10:00", 100.0, -50.0), ("2025-01-08T11:00", -30.0, -40.0)],
                           "b": [("2025-01-06T09:00", 20.0, 0.0)]}, {"a": 2, "b": 1})
    assert [str(d) for d in cal] == ["2025-01-06", "2025-01-07", "2025-01-08"]
    assert gg == [[(20.0, 0.0), (200.0, -100.0)], [], [(-60.0, -80.0)]]       # in ordine di uscita, a size
    r = live.rischio(gg * 50, 100000, VERIFICA["rischio"], {"a": -30.0, "b": 20.0}, {"a": 2, "b": 1})
    assert r["giorno_peggiore"]["valore"] == pytest.approx(-80.0) and r["giorno_peggiore"]["passa"]
    assert r["trade_peggiore"]["per_strategia"]["a"]["valore"] == -60 and r["dd_p95_12m"]["passa"]


def test_verifica_e_portafoglio(lab, monkeypatch):  # noqa: F811
    v1 = impostazioni.ultima(lab, "verifica_live")
    assert v1["corpo"]["bozza"] and impostazioni.verifica(lab, "verifica_live")["ok"]    # la bozza v1 resta valida
    with pytest.raises(Invalida, match="da confermare"):
        impostazioni.salva(lab, "verifica_live", VERIFICA | {"da_confermare": ["edge.anni_min"]}, "n", "mario", 1)
    with pytest.raises(Invalida, match="edge.t_min"):
        impostazioni.salva(lab, "verifica_live", VERIFICA | {"edge": VERIFICA["edge"] | {"t_min": 2.5}}, "n", "mario", 1)
    with pytest.raises(Invalida, match="dal_vivo"):
        impostazioni.salva(lab, "verifica_live", {k: v for k, v in VERIFICA.items() if k != "dal_vivo"}, "n", "mario", 1)
    assert impostazioni.salva(lab, "verifica_live", VERIFICA, "decisioni del 09/12", "mario", 1)["versione"] == 2
    assert ingressi.versioni(lab, "live")["prova_possibile"] is True

    # OBO: edge spesso, ma nessun dal vivo (il fixture non ha il modello) e il trade peggiore oltre lo 0,5%
    p = ingressi.prova_ingresso(lab, "live", "overnight_bias_orb", "mario")
    m = p["metriche"]
    assert p["esito"] == "non passa" and p["destinazione"] == "live" and p["book_versione"] == 0
    assert m["controlli"]["edge"] and not m["controlli"]["dal_vivo"]
    assert m["edge"]["lordo_x_costo"]["valore"] > 4 and m["rischio"]["conto"] == 100000
    assert m["scalino_iniziale"]["micro"] == 1 and "forward" in " ".join(p["avvisi"])
    assert "PROVA D'INGRESSO LIVE" in p["output"]
    with pytest.raises(Doppione):
        ingressi.prova_ingresso(lab, "live", "overnight_bias_orb", "mario")
    assert stati(lab, "live")["overnight_bias_orb"] == "non entra"

    # il blocco morbido anche sul primo portafoglio: senza prova passata serve la deroga
    pf = {"conto": 100000, "deciso_il": "2026-12-09", "strategie": [{"slug": "overnight_bias_orb", "micro": 3}]}
    with pytest.raises(SenzaProva, match="overnight_bias_orb"):
        impostazioni.salva(lab, "portafoglio_live", pf, "primo", "mario", 0)
    with pytest.raises(Invalida):
        impostazioni.salva(lab, "portafoglio_live", pf | {"strategie": [{"slug": "overnight_bias_orb", "micro": 3,
                                                                          "scalino": 0}]}, "n", "mario", 0)
    pf["strategie"][0]["deroga"] = "prova del test"
    assert impostazioni.salva(lab, "portafoglio_live", pf, "primo", "mario", 0)["versione"] == 1
    assert stati(lab, "live")["overnight_bias_orb"] == "attiva"
    with pytest.raises(Rifiutata, match="già nel portafoglio"):
        ingressi.prova_ingresso(lab, "live", "overnight_bias_orb", "mario")

    # una candidata con il dal vivo buono e il rischio dentro passa, contro il portafoglio v1, e poi entra
    monkeypatch.setattr(live, "ultimo_dal_vivo", lambda *a: {"stato": "buona", "trade": 40, "il": "2026-12-09"})
    larga = VERIFICA | {"rischio": VERIFICA["rischio"] | {"trade_peggiore_max_pct": 2, "dd_book_p95_12m_max_pct": 20,
                                                         "giorno_peggiore_book_max_pct": 5},
                        "edge": VERIFICA["edge"] | {"edge_lordo_min_x_costo": 1, "peggiori_12m_min_frazione_anno_medio": -5}}
    impostazioni.salva(lab, "verifica_live", larga, "larga per il test", "mario", 2)
    q = ingressi.prova_ingresso(lab, "live", "vaultbreak_v8", "mario")
    assert q["esito"] == "passa" and q["book_versione"] == 1 and q["metriche"]["controlli"]["dal_vivo"]
    assert [x["slug"] for x in q["opzioni"]["portafoglio"]] == ["overnight_bias_orb", "vaultbreak_v8"]
    assert q["metriche"]["rischio"]["trade_peggiore"]["per_strategia"]["overnight_bias_orb"]["valore"] < \
        q["metriche"]["rischio"]["trade_peggiore"]["per_strategia"]["vaultbreak_v8"]["valore"]       # OBO a 3 micro
    assert stati(lab, "live")["vaultbreak_v8"] == "pronta"
    due = pf | {"strategie": pf["strategie"] + [{"slug": "vaultbreak_v8", "micro": 2}]}
    assert impostazioni.salva(lab, "portafoglio_live", due, "VB8 entra", "mario", 1)["versione"] == 2
    assert stati(lab, "live")["vaultbreak_v8"] == "attiva"
