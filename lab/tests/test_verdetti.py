"""Giudizi e verdetti sul DB, con i report veri di multicharts (Export Time spostato a oggi, così entrano
dopo il blocco della SPEC: i trade e le misure restano quelli)."""
import datetime as dt
import io
import re

import openpyxl
import pytest

from lab import catena, strategie as st, verdetti as vd
from lab.semina import TRADING_LAB, semina

MC = TRADING_LAB / "multicharts" / "strategies"
OBO = MC / "OvernightBiasORB"
pytestmark = pytest.mark.skipif(not (OBO / "reports" / "OBO_S2_IS_2020-2024.xlsx").exists(),
                                reason="servono i report di multicharts")


def ridata(path) -> bytes:
    wb = openpyxl.load_workbook(path)
    for r in wb["Settings"].iter_rows():
        if r[0].value == "Export Time":
            r[1].value = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


@pytest.fixture(scope="module")
def obo_file():
    return {n: ridata(OBO / "reports" / n) for n in
            ("OBO_S1_100gg.xlsx", "OBO_S1_100gg_x10.xlsx", "OBO_S2_IS_2020-2024.xlsx", "OBO_S5_OOS_2025-2026.xlsx")}


@pytest.fixture
def obo(conn, obo_file):
    semina(conn, TRADING_LAB)
    st.crea(conn, "obo", "Overnight Bias ORB", "user", "intraday", "NQ")
    st.scrivi_documento(conn, "obo", "spec", (OBO / "SPEC.md").read_text(encoding="utf8"), "agente")
    st.blocca_spec(conn, "obo", 1)
    ids = {}
    for nome, fase in (("OBO_S1_100gg.xlsx", "s1"), ("OBO_S1_100gg_x10.xlsx", "s1"),
                       ("OBO_S2_IS_2020-2024.xlsx", "is"), ("OBO_S5_OOS_2025-2026.xlsx", "oos")):
        ids[nome] = st.carica_report(conn, "obo", fase, 1, nome, obo_file[nome], "mario")["id"]
    return conn, ids


def test_obo_dal_s1_al_validated(obo):
    conn, ids = obo
    with pytest.raises(st.Rifiutata, match="is richiede prima s1"):
        vd.giudica(conn, "obo", "is", ids["OBO_S2_IS_2020-2024.xlsx"], "giudice")
    g1 = vd.giudica(conn, "obo", "s1", ids["OBO_S1_100gg.xlsx"], "giudice", report_x10_id=ids["OBO_S1_100gg_x10.xlsx"],
                    entrata="0900-1215", max_giorno=4, flat=True)
    assert g1["esito_script"] == "passa" and g1["metriche"]["n"] == 33 and round(g1["metriche"]["t"], 2) == 0.92
    assert "OK   scaling x10 (OBO_S1_100gg_x10.xlsx)" in g1["output"]
    assert set(g1["giudici"]) == {"check_report.py", "prop_sim.py", "gate_marginale.py"}
    vd.verbale(conn, g1["id"], "giudice")
    with pytest.raises(st.Rifiutata, match="oos richiede prima is"):
        vd.giudica(conn, "obo", "oos", ids["OBO_S5_OOS_2025-2026.xlsx"], "giudice")
    gi = vd.giudica(conn, "obo", "is", ids["OBO_S2_IS_2020-2024.xlsx"], "giudice")
    assert (gi["esito_script"], gi["via"], gi["k"], gi["soglia_t"]) == ("passa", "B", 1, 0.5)
    assert round(gi["metriche"]["t"], 2) == 4.51 and gi["metriche"]["n"] == 455
    assert vd.verbale(conn, gi["id"], "giudice", nota="passa con margine")["verdetti"][0]["esito"] == "passa"
    assert st.stato(conn, "obo")["stato"] == "TESTING"
    go = vd.giudica(conn, "obo", "oos", ids["OBO_S5_OOS_2025-2026.xlsx"], "giudice")
    assert go["esito_script"] == "passa" and go["via"] == "B" and round(go["metriche"]["t"], 2) == 2.19
    assert go["opzioni"]["dd_is"] == pytest.approx(gi["metriche"]["dd"]) and go["opzioni"]["via_is"] == "B"
    vd.verbale(conn, go["id"], "giudice")
    s = st.stato(conn, "obo")
    assert s["stato"] == "VALIDATED" and s["verdetti"] == {"s1": "passa", "is": "passa", "oos": "passa"}
    with pytest.raises(st.Doppione, match="già un verdetto oos"):
        vd.giudica(conn, "obo", "oos", ids["OBO_S5_OOS_2025-2026.xlsx"], "giudice")
    st.scrivi_documento(conn, "obo", "spec", "SPEC cambiata", "agente")
    with pytest.raises(st.Rifiutata, match="una SPEC nuova è una variante"):
        st.blocca_spec(conn, "obo", 2)
    assert [v["kind"] for v in catena.voci(conn, "registro")].count("verdetto") == 3
    assert catena.verifica(conn, "registro")["ok"]


def test_l_esito_e_quello_dello_script(obo):
    conn, ids = obo
    g1 = vd.giudica(conn, "obo", "s1", ids["OBO_S1_100gg.xlsx"], "giudice", report_x10_id=ids["OBO_S1_100gg_x10.xlsx"],
                    entrata="1000-1100", max_giorno=4, flat=True)
    assert g1["esito_script"] == "bug"                          # finestra sbagliata: ingressi fuori
    with pytest.raises(st.Rifiutata, match="i controlli dicono bug"):
        vd.verbale(conn, g1["id"], "giudice", esito="passa")
    vd.verbale(conn, g1["id"], "giudice", nota="chiedo la finestra a Mario", esito="sospeso")
    vd.verbale(conn, g1["id"], "giudice", nota="finestra sbagliata nel giudizio", esito="bug")
    with pytest.raises(st.Doppione, match="ha già un verdetto"):
        vd.verbale(conn, g1["id"], "giudice", nota="ancora", esito="bug")
    g2 = vd.giudica(conn, "obo", "s1", ids["OBO_S1_100gg.xlsx"], "giudice", report_x10_id=ids["OBO_S1_100gg_x10.xlsx"],
                    entrata="0900-1215", max_giorno=4, flat=True)   # bug lascia rigiudicare
    vd.verbale(conn, g2["id"], "giudice")
    with pytest.raises(st.Doppione, match="già un verdetto s1"):
        vd.giudica(conn, "obo", "s1", ids["OBO_S1_100gg.xlsx"], "giudice")


def test_non_passa_e_cimitero(conn):
    vw = MC / "VWAP_Pullback"
    if not (vw / "reports" / "VWAPADX_S2_IS_2020-2024.xlsx").exists():
        pytest.skip("report VWAP ADX non presente")
    semina(conn, TRADING_LAB)
    st.crea(conn, "vwap_adx", "VWAP Pullback + ADX", "user", "intraday", "NQ")
    st.scrivi_documento(conn, "vwap_adx", "spec", (vw / "SPEC_ADX.md").read_text(encoding="utf8"), "agente")
    st.blocca_spec(conn, "vwap_adx", 1)
    s1 = st.carica_report(conn, "vwap_adx", "s1", 1, "s1.xlsx", ridata(vw / "reports" / "VWAPADX_S1_100gg.xlsx"), "mario")
    is_ = st.carica_report(conn, "vwap_adx", "is", 1, "is.xlsx", ridata(vw / "reports" / "VWAPADX_S2_IS_2020-2024.xlsx"), "mario")
    testo = (vw / "verdicts" / "SPEC_ADX_s1.md").read_text(encoding="utf8")
    e = re.search(r"ingressi dentro (\d{4})-(\d{4})", testo)
    g1 = vd.giudica(conn, "vwap_adx", "s1", s1["id"], "giudice", entrata=f"{e.group(1)}-{e.group(2)}" if e else None)
    vd.verbale(conn, g1["id"], "giudice", nota="s1 per arrivare all'IS", esito=None if g1["esito_script"] == "passa" else "bug")
    if vd.finale(conn, "vwap_adx", "s1") is None:
        pytest.skip("lo s1 di VWAP ADX non passa con queste opzioni")
    gi = vd.giudica(conn, "vwap_adx", "is", is_["id"], "giudice")
    assert gi["esito_script"] == "non passa" and round(gi["metriche"]["t"], 2) == 0.58
    with pytest.raises(st.Rifiutata, match="non si cambia"):
        vd.verbale(conn, gi["id"], "giudice", esito="passa", nota="mi piace")
    vd.verbale(conn, gi["id"], "giudice")
    s = st.stato(conn, "vwap_adx")
    assert s["stato"] == "DEBUNKED" and s["cimitero"] == "is" and s["uccisa"] is None
    with pytest.raises(st.Rifiutata, match="cimitero"):
        vd.giudica(conn, "vwap_adx", "is", is_["id"], "giudice")


def test_k_della_famiglia_conta_le_varianti(conn):
    from lab.tests.test_strategie import xlsx
    semina(conn, TRADING_LAB)
    tr = [(dt.datetime(2024, 3, d, 9, 30), 18000.0, dt.datetime(2024, 3, d, 15, 0), 18000.0 + p, p * 20.0)
          for d, p in ((4, 10), (5, -5), (6, 8), (7, -4), (8, 12))]
    ora = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)

    def con_input(stop):
        wb = openpyxl.load_workbook(io.BytesIO(xlsx(tr, export=ora)))
        for r in wb["Settings"].iter_rows():
            if r[0].value == "StopPts":
                r[1].value = str(stop)
        b = io.BytesIO()
        wb.save(b)
        return b.getvalue()

    st.crea(conn, "madre", "madre", "user", "intraday", "NQ")
    st.crea(conn, "figlia", "figlia", "user", "intraday", "NQ", madre="madre")
    for s in ("madre", "figlia"):
        st.scrivi_documento(conn, s, "spec", "via: B\n", "agente")
        st.blocca_spec(conn, s, 1)
    a = st.carica_report(conn, "madre", "is", 1, "a.xlsx", con_input(90), "mario")["id"]
    st.carica_report(conn, "madre", "is", 1, "a_motore.xlsx", con_input("90.0"), "mario")      # stessa variante
    st.carica_report(conn, "madre", "is", 1, "b.xlsx", con_input(120), "mario")                # variante nuova
    c = st.carica_report(conn, "figlia", "is", 1, "c.xlsx", con_input(150), "mario")["id"]
    assert vd.famiglia(conn, "figlia") == ["figlia", "madre"]
    assert vd.k_famiglia(conn, "madre", a) == 3 and vd.k_famiglia(conn, "figlia", c) == 3
