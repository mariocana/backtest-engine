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


def _costruisci(conn, ids):
    """s1, is e oos di OBO, ciascuno con il suo verbale."""
    for fase, rep, kw in (("s1", ids["OBO_S1_100gg.xlsx"], {"report_x10_id": ids["OBO_S1_100gg_x10.xlsx"],
                                                           "entrata": "0900-1215", "max_giorno": 4, "flat": True}),
                          ("is", ids["OBO_S2_IS_2020-2024.xlsx"], {}), ("oos", ids["OBO_S5_OOS_2025-2026.xlsx"], {})):
        vd.verbale(conn, vd.giudica(conn, "obo", fase, rep, "giudice", **kw)["id"], "giudice")


def test_obo_costruzione_senza_soglie_di_edge(obo):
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
    assert (gi["esito_script"], gi["via"], gi["k"], gi["soglia_t"]) == ("valido", None, None, None)
    assert round(gi["metriche"]["t"], 2) == 4.51 and gi["metriche"]["n"] == 455 and "COSTRUZIONE (IS)" in gi["output"]
    assert gi["pipeline_versione"] == 1
    with pytest.raises(st.Rifiutata, match="non si cambia"):
        vd.verbale(conn, gi["id"], "giudice", esito="passa")
    assert vd.verbale(conn, gi["id"], "giudice")["verdetti"][0]["esito"] == "valido"
    assert st.stato(conn, "obo")["stato"] == "TESTING"
    go = vd.giudica(conn, "obo", "oos", ids["OBO_S5_OOS_2025-2026.xlsx"], "giudice")
    assert go["esito_script"] == "valido" and round(go["metriche"]["t"], 2) == 2.19
    vd.verbale(conn, go["id"], "giudice")
    s = st.stato(conn, "obo")
    assert s["stato"] == "TESTING" and s["verdetti"] == {"s1": "passa", "is": "valido", "oos": "valido"}
    assert s["verifiche"] == {"prop": None, "prop_via": None, "live": None}       # costruita, non ancora verificata
    with pytest.raises(st.Doppione, match="già un verdetto oos"):
        vd.giudica(conn, "obo", "oos", ids["OBO_S5_OOS_2025-2026.xlsx"], "giudice")
    st.scrivi_documento(conn, "obo", "spec", "SPEC cambiata", "agente")
    with pytest.raises(st.Rifiutata, match="una SPEC nuova è una variante"):
        st.blocca_spec(conn, "obo", 2)
    assert [v["kind"] for v in catena.voci(conn, "registro")].count("verdetto") == 3
    assert catena.verifica(conn, "registro")["ok"]


def test_verifica_prop_che_non_passa_non_uccide(obo):
    """Senza book resta solo la via A: OBO ha WR 53,8% e R:R 1,45 nell'IS, fuori dal profilo prop. Non passa,
    e la strategia resta dov'è: la uccide solo Mario."""
    conn, ids = obo
    oos = ids["OBO_S5_OOS_2025-2026.xlsx"]
    with pytest.raises(st.Rifiutata, match="prop richiede prima oos"):
        vd.giudica_prop(conn, "obo", oos, 1, [], "giudice")
    _costruisci(conn, ids)
    with pytest.raises(st.Rifiutata, match="non un oos di obo"):
        vd.giudica_prop(conn, "obo", ids["OBO_S2_IS_2020-2024.xlsx"], 1, [], "giudice")
    gp = vd.giudica_prop(conn, "obo", oos, 1, [], "giudice")
    assert (gp["fase"], gp["esito_script"], gp["via"], gp["pipeline_versione"]) == ("prop", "non passa", None, 1)
    assert gp["metriche"]["via_a"] is False and gp["metriche"]["book"] is None
    assert "WR >= 55%" in gp["output"] and "nessun book di riferimento" in gp["output"]
    assert "cimitero" not in gp["output"]
    vd.verbale(conn, gp["id"], "giudice")
    s = st.stato(conn, "obo")
    assert s["stato"] == "TESTING" and s["cimitero"] is None and s["verifiche"]["prop"] == "non passa"
    with pytest.raises(st.Doppione, match="già un verdetto prop"):
        vd.giudica_prop(conn, "obo", oos, 1, [], "giudice")
    with pytest.raises(st.Rifiutata, match="in live va solo una strategia verificata"):
        st.metti_live(conn, "obo", True, "mi piace", "mario")
    st.uccidi(conn, "obo", "user", "non va bene per la prop, il live è lontano", "mario")
    assert st.stato(conn, "obo")["stato"] == "DEBUNKED"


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


def test_senza_edge_la_costruzione_va_avanti(conn):
    """VWAP ADX, t 0,58 nell'IS: con lab.py era cimitero; ora l'IS è valido e decidono le verifiche."""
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
    assert gi["esito_script"] == "valido" and round(gi["metriche"]["t"], 2) == 0.58
    with pytest.raises(st.Rifiutata, match="non si cambia"):
        vd.verbale(conn, gi["id"], "giudice", esito="non passa", nota="non mi piace")
    vd.verbale(conn, gi["id"], "giudice")
    s = st.stato(conn, "vwap_adx")
    assert s["stato"] == "TESTING" and s["cimitero"] is None and s["verdetti"]["is"] == "valido"
    st.uccidi(conn, "vwap_adx", "user", "t 0,58: nessun edge, e per la prop non serve", "mario")
    assert st.stato(conn, "vwap_adx")["stato"] == "DEBUNKED"
    with pytest.raises(st.Rifiutata, match="uccisa"):
        vd.giudica(conn, "vwap_adx", "oos", is_["id"], "giudice")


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


# ---------------------------------------------------------------- la verifica prop (pipeline generale)

def test_obo_fino_a_live_con_il_book_di_dpb(obo):
    """La verifica prop passa con il book: gli stessi numeri del gate marginale di lab.py (il golden)."""
    conn, ids = obo
    dpb_oos = MC / "DriftPullback" / "reports" / "DPB_S5_OOS_2025-2026.xlsx"
    if not dpb_oos.exists():
        pytest.skip("manca l'OOS di DriftPullback")
    st.crea(conn, "dpb", "DriftPullback", "user", "intraday", "NQ")
    st.scrivi_documento(conn, "dpb", "spec", "regole", "agente")
    st.blocca_spec(conn, "dpb", 1)
    dpb = st.carica_report(conn, "dpb", "oos", 1, dpb_oos.name, ridata(dpb_oos), "mario")["id"]
    oos = ids["OBO_S5_OOS_2025-2026.xlsx"]
    _costruisci(conn, ids)
    with pytest.raises(st.Rifiutata, match="l'OOS di un'altra strategia"):
        vd.giudica_prop(conn, "obo", oos, 1, [{"report_id": oos, "micro": 1}], "giudice")
    gp = vd.giudica_prop(conn, "obo", oos, 1, [{"report_id": dpb, "micro": 2}], "giudice")
    m = gp["metriche"]["book"]
    assert (gp["esito_script"], gp["via"], m["delta_iid_pp"], m["delta_contiguo_pp"], m["giornata_peggiore"]) == \
        ("passa", "book", 2.9, 6.5, -1104.0)
    assert gp["metriche"]["via_a"] is False and gp["metriche"]["trade_peggiore_ok"]
    assert gp["prop_eval_versione"] == 1 and gp["opzioni"]["prop"] == "lucidflex_50k" and gp["avvisi"] == []
    assert "SOGLIE DI verifica_prop" in gp["output"] and "alza il pass rate del book" in gp["output"]
    vd.verbale(conn, gp["id"], "giudice")
    s = st.stato(conn, "obo")
    assert s["stato"] == "VALIDATED" and s["verifiche"] == {"prop": "passa", "prop_via": "book", "live": None}
    # in live la mette Mario, e la toglie quando vuole (per esempio se cambia il book)
    assert st.metti_live(conn, "obo", True, "entra nel book a 1 micro", "mario")["stato"] == "LIVE"
    with pytest.raises(st.Doppione, match="già in live"):
        st.metti_live(conn, "obo", True, "di nuovo", "mario")
    assert st.metti_live(conn, "obo", False, "fuori: cambia il book", "mario")["stato"] == "VALIDATED"


def test_dal_motore_s1_is_oos_e_replica(conn, tmp_path, monkeypatch):
    """Tutto col motore su dati sintetici con deriva al rialzo: s1, is, l'OOS come passo di pipeline, la replica."""
    from lab import run
    from lab.tests.test_run import MOTORE, STRATEGIA, scrivi_csv
    monkeypatch.setenv("LAB_DATI", str(tmp_path / "dati"))
    monkeypatch.delenv("DATALAKE_URL", raising=False)
    scrivi_csv(tmp_path / "dati" / "multicharts" / "NQ_1min.csv", giorni=165, dal=dt.date(2024, 8, 1), deriva=0.05)
    semina(conn, TRADING_LAB)
    st.crea(conn, "sintetica", "Sintetica", "user", "intraday", "NQ")
    st.scrivi_documento(conn, "sintetica", "spec", "## Pre-registrazione\nvia: B\nk-varianti: 1\n", "agente")
    st.blocca_spec(conn, "sintetica", 1)
    st.carica_codice(conn, "sintetica", "python", STRATEGIA, "s.py", 1, "agente", MOTORE)

    def gira(tipo, ruolo="mario"):
        run.chiedi(conn, "sintetica", tipo, ruolo)
        f = run.esegui_prossima(conn)
        assert f["stato"] == "fatta", f["errore"]
        return f

    with pytest.raises(st.Rifiutata, match="solo dopo l'IS giudicato valido"):
        run.chiedi(conn, "sintetica", "oos", "giudice")
    f = gira("s1")
    g1 = vd.giudica(conn, "sintetica", "s1", f["report_ids"][0], "giudice", report_x10_id=f["report_ids"][1],
                    entrata="0935-0935", max_giorno=1, flat=True)   # MC scrive la chiusura della barra del fill
    assert g1["esito_script"] == "passa", g1["output"][-1200:]
    vd.verbale(conn, g1["id"], "giudice")
    gi = vd.giudica(conn, "sintetica", "is", gira("is")["report_ids"][0], "giudice")
    assert gi["esito_script"] == "valido", gi["output"][-800:]
    vd.verbale(conn, gi["id"], "giudice")
    with pytest.raises(st.Vietato):
        run.chiedi(conn, "sintetica", "oos", "agente")
    fo = gira("oos", "giudice")
    assert fo["dal"] == "2025-01-01"
    with pytest.raises(st.Doppione, match="una volta sola"):
        run.chiedi(conn, "sintetica", "oos", "mario")
    go = vd.giudica(conn, "sintetica", "oos", fo["report_ids"][0], "giudice")
    assert "replica in MultiCharts" in " ".join(go["avvisi"])
    vd.verbale(conn, go["id"], "giudice")
    assert st.stato(conn, "sintetica")["stato"] == "TESTING"           # costruita: le verifiche dicono il resto

    # la replica: lo stesso report "da MultiCharts" (senza la riga Fonte del motore) è ok;
    # uno con i prezzi d'uscita spostati non lo è, e ferma la strategia
    _, motore = st.xlsx(conn, fo["report_ids"][0])

    def come_mc(sposta=0.0):
        wb = openpyxl.load_workbook(io.BytesIO(motore))
        for r in wb["Settings"].iter_rows():
            if r[0].value == "Fonte":
                r[1].value = "MultiCharts"
        if sposta:
            for r in wb["List of Trades"].iter_rows():
                if isinstance(r[2].value, str) and r[2].value.startswith("Exit"):
                    r[6].value = r[6].value + sposta
        b = io.BytesIO()
        wb.save(b)
        return b.getvalue()

    mc_ok = st.carica_report(conn, "sintetica", "oos", 1, "SIN_S5_OOS_mc.xlsx", come_mc(), "mario")
    assert mc_ok["fonte"] == "mc"
    with pytest.raises(st.Rifiutata, match="è del motore"):
        vd.replica(conn, go["id"], fo["report_ids"][0], "giudice")
    r = vd.replica(conn, go["id"], mc_ok["id"], "giudice")
    assert r["esito"] == "ok" and r["quota"] == 1.0 and abs(r["scarto"]) < 1e-9
    assert st.stato(conn, "sintetica")["repliche"] == {"oos": "ok"} and st.stato(conn, "sintetica")["ferma"] == []

    # una replica dello s1 con le uscite spostate di 3 punti non regge: la strategia si ferma
    _, s1_motore = st.xlsx(conn, f["report_ids"][0])
    motore = s1_motore
    mc_ko = st.carica_report(conn, "sintetica", "s1", 1, "SIN_S1_mc.xlsx", come_mc(sposta=3.0), "mario")
    r2 = vd.replica(conn, g1["id"], mc_ko["id"], "giudice")
    assert r2["esito"] == "non ok" and r2["quota"] == 1.0 and abs(r2["scarto"]) > 0.10
    s = st.stato(conn, "sintetica")
    assert s["repliche"] == {"oos": "ok", "s1": "non ok"} and s["ferma"] == ["s1"]
