"""Il simulatore: sui report veri (DPB, Gold pct1, Overnight Bias dallo storico: il book del 04/11) dà gli stessi numeri di book_sim.py
lanciato a mano (la copia di lab/giudici, con prop_firms.ini di lab/semi), con le stesse regole e gli stessi costi."""
import re
import shutil
import subprocess
import sys

import pytest

from lab import archivio
from lab import simulatore, storico
from lab import strategie as st
from lab.semina import SEMI, TRADING_LAB, semina
from lab.strategie import Rifiutata

pytestmark = pytest.mark.skipif(not archivio.disponibile(),
                                reason="servono i report di multicharts/strategies (sul disco o nel Lab)")
BOOK = ("drift_pullback", "gold_asian_range_pct1", "overnight_bias_orb")


@pytest.fixture
def lab(conn):
    semina(conn, TRADING_LAB)
    storico.importa(conn, storico.piano([v for v in storico.MANIFESTO if v.slug in BOOK + ("gold_asian_range",)]))
    return conn


def test_come_book_sim_a_mano(lab, tmp_path):
    micro = [[2, 0, 0], [1, 1, 1], [2, 1, 1]]
    s = simulatore.chiedi(lab, {"strategie": [{"slug": x} for x in BOOK], "micro": micro, "dal": "2025-01-01",
                                "al": "2026-10-15", "n_sim": 2000,
                                "funded": {"migliori": 1, "soglie": [3000], "n_sim": 300}}, "mario")
    assert s["stato"] == "in coda" and s["richiesta"]["prop"] == ["lucidflex_50k"]
    gar = next(p for p in s["richiesta"]["strategie"] if p["slug"] == "gold_asian_range_pct1")
    assert gar["nome_file"] == "GAR_S5_OOS_A_pct1_2025-2026.xlsx"                  # il rappresentativo: l'OOS di pct1
    assert gar["costi"]["lucidflex_50k"] == {"report_rt": 25.0, "micro_rt": 2.6,     # GC: 12,50 per lato, MGC
                                             "slippage_micro_rt": 0.0, "slippage_tick_per_lato": 0}  # senza slippage
    f = simulatore.esegui_prossima(lab, "test")
    assert f["stato"] == "fatta", f["errore"]
    assert simulatore.esegui_prossima(lab, "test") is None
    p = f["risultato"]["prop"]["lucidflex_50k"]
    assert [r["micro"] for r in p["righe"]] == micro and p["dal"] >= "2025-01-01" and p["al"] <= "2026-10-15"
    assert len(f["risultato"]["correlazioni"]) == 3
    assert all(r["iid_lo"] <= r["iid"] <= r["iid_hi"] for r in p["righe"])
    fu = f["risultato"]["funded"]
    assert fu["sezione"] == "lucidflex_50k_funded" and len(fu["righe"]) == 1 and fu["righe"][0]["migliore"]["soglia"] == 3000

    # lo stesso conto con book_sim.py lanciato a mano, con il prop_firms.ini di partenza
    for f in simulatore.FILE:
        shutil.copy(simulatore.giudice.GIUDICI / f, tmp_path / f)
    shutil.copy(SEMI / "prop_firms.ini", tmp_path / "prop_firms.ini")
    rep = {p["slug"]: st.report(lab, p["report_id"], con_trade=False)["nome_file"] for p in s["richiesta"]["strategie"]}
    cart = {"drift_pullback": "DriftPullback", "gold_asian_range_pct1": "GoldAsianRange", "overnight_bias_orb": "OvernightBiasORB"}
    arg = []
    for slug, extra in (("drift_pullback", ""), ("gold_asian_range_pct1", ":25:MGC"), ("overnight_bias_orb", "")):
        f = archivio.su_disco(TRADING_LAB / "multicharts" / "strategies" / cart[slug] / "reports" / rep[slug], tmp_path / "mc")
        arg += ["--strat", f"{slug}={f}{extra}"]
    out = subprocess.run([sys.executable, str(tmp_path / "book_sim.py"), *arg, "--micro", "2/0/0,1/1/1,2/1/1",
                          "--dal", "2025-01-01", "--al", "2026-10-15", "--sim", "2000"],
                         cwd=TRADING_LAB / "multicharts", capture_output=True, text=True, check=True).stdout
    for r in p["righe"]:
        riga = next(x for x in out.splitlines() if x.startswith("/".join(map(str, r["micro"])) + " "))
        iid, cont = (float(x) for x in re.findall(r"\|\s+([\d.]+)%\s+([\d.]+)%", riga)[0])
        assert (round(r["iid"], 1), round(r["contiguo"], 1)) == (iid, cont), riga
        assert round(r["net"]) == float(riga.split()[1])


def test_richieste_sbagliate(lab):
    with pytest.raises(Rifiutata, match="prop sconosciute"):
        simulatore.chiedi(lab, {"strategie": [{"slug": "drift_pullback"}], "prop": ["nessuna"]}, "mario")
    with pytest.raises(Rifiutata, match="ogni combinazione vuole 2"):
        simulatore.chiedi(lab, {"strategie": [{"slug": "drift_pullback"}, {"slug": "overnight_bias_orb"}],
                                "micro": [[1]]}, "mario")
    oos_obo = st.rappresentativi(lab, "overnight_bias_orb", st.eventi(lab, "overnight_bias_orb"))["oos"]
    with pytest.raises(Rifiutata, match="serve un IS o un OOS di drift_pullback"):
        simulatore.chiedi(lab, {"strategie": [{"slug": "drift_pullback", "report_id": oos_obo}]}, "mario")
    with pytest.raises(Rifiutata, match="richiesta"):
        simulatore.chiedi(lab, {"strategie": []}, "mario")
    # la griglia di default: 0, 1, 2 per strategia, almeno una accesa
    s = simulatore.chiedi(lab, {"strategie": [{"slug": "drift_pullback"}, {"slug": "overnight_bias_orb"}]}, "mario")
    assert len(s["richiesta"]["micro"]) == 8
    assert [x["id"] for x in simulatore.elenco(lab)] == [s["id"]]
