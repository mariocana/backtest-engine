"""Giudizi e verdetti sul DB, con i report veri di multicharts (Export Time spostato a oggi, così entrano
dopo il blocco della SPEC: i trade e le misure restano quelli)."""
import datetime as dt
import io
import re

import openpyxl
import pytest

from lab import archivio
from lab import catena, impostazioni, ingressi, strategie as st, verdetti as vd, verifica_book
from lab.semina import TRADING_LAB, semina
from lab.tests import aiuti

MC = TRADING_LAB / "multicharts" / "strategies"
OBO = MC / "OvernightBiasORB"
pytestmark = pytest.mark.skipif(not archivio.disponibile() or not archivio.esiste(OBO / "reports" / "OBO_S2_IS_2020-2024.xlsx"),
                                reason="servono i report di multicharts")


def ridata(path) -> bytes:
    wb = openpyxl.load_workbook(io.BytesIO(archivio.leggi(path)))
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
    aiuti.revisione(conn, "obo")                       # il report OOS di MultiCharts la vuole (lab/cancelli.py)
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
    assert st.stato(conn, "obo")["passo"] == "oos" and st.stato(conn, "obo")["uccisa"] is None
    go = vd.giudica(conn, "obo", "oos", ids["OBO_S5_OOS_2025-2026.xlsx"], "giudice")
    assert go["esito_script"] == "valido" and round(go["metriche"]["t"], 2) == 2.19
    vd.verbale(conn, go["id"], "giudice")
    s = st.stato(conn, "obo")
    assert s["verdetti"] == {"s1": "passa", "is": "valido", "oos": "valido"}
    assert "stato" not in s and "verifiche" not in s           # costruita: niente stato di giudizio (02/12/2026)
    with pytest.raises(st.Doppione, match="già un verdetto oos"):
        vd.giudica(conn, "obo", "oos", ids["OBO_S5_OOS_2025-2026.xlsx"], "giudice")
    st.scrivi_documento(conn, "obo", "spec", "SPEC cambiata", "agente")
    with pytest.raises(st.Rifiutata, match="una SPEC nuova è una variante"):
        st.blocca_spec(conn, "obo", 2)
    assert [v["kind"] for v in catena.voci(conn, "registro")].count("verdetto") == 3
    assert catena.verifica(conn, "registro")["ok"]


def test_la_verifica_prop_e_la_prova_d_ingresso(obo):
    """Dal 02/12/2026 la verifica prop non si giudica: è la prova d'ingresso contro il book in vigore. Senza book
    non si fa; con un book di sole altre strategie OBO non passa la via A (WR 53,8% e R:R 1,45 nell'IS), e resta
    dov'è: la uccide solo Mario."""
    conn, ids = obo
    oos = ids["OBO_S5_OOS_2025-2026.xlsx"]
    with pytest.raises(st.Rifiutata, match="prova d'ingresso"):
        vd.giudica(conn, "obo", "prop", oos, "giudice")
    assert ingressi._oos_e_is(conn, "obo") == (None, None)               # la prova d'ingresso vuole i giudicati
    _costruisci(conn, ids)
    assert ingressi._oos_e_is(conn, "obo") == (oos, ids["OBO_S2_IS_2020-2024.xlsx"])
    with pytest.raises(st.Rifiutata, match="nessun book"):
        verifica_book.calcola(conn, "obo", "lucidflex_50k")
    s = st.stato(conn, "obo")
    assert s["uccisa"] is None and s["cimitero"] is None and set(s["verdetti"]) == {"s1", "is", "oos"}
    st.uccidi(conn, "obo", "user", "non va bene per la prop, il live è lontano", "mario")
    assert st.stato(conn, "obo")["uccisa"]["passo"] == "user"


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
    if not archivio.esiste(vw / "reports" / "VWAPADX_S2_IS_2020-2024.xlsx"):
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
    assert s["uccisa"] is None and s["cimitero"] is None and s["verdetti"]["is"] == "valido"
    st.uccidi(conn, "vwap_adx", "user", "t 0,58: nessun edge, e per la prop non serve", "mario")
    assert st.stato(conn, "vwap_adx")["uccisa"] is not None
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

def test_obo_entra_nel_book_di_dpb(obo):
    """La prova d'ingresso passa con il book: gli stessi numeri del gate marginale di lab.py (il golden)."""
    conn, ids = obo
    dpb_oos = MC / "DriftPullback" / "reports" / "DPB_S5_OOS_2025-2026.xlsx"
    if not archivio.esiste(dpb_oos):
        pytest.skip("manca l'OOS di DriftPullback")
    st.crea(conn, "dpb", "DriftPullback", "user", "intraday", "NQ")
    st.scrivi_documento(conn, "dpb", "spec", "regole", "agente")
    st.blocca_spec(conn, "dpb", 1)
    aiuti.revisione(conn, "dpb")
    dpb = st.carica_report(conn, "dpb", "oos", 1, dpb_oos.name, ridata(dpb_oos), "mario")["id"]
    oos = ids["OBO_S5_OOS_2025-2026.xlsx"]
    _costruisci(conn, ids)
    impostazioni.salva(conn, "book", {"prop": "lucidflex_50k", "deciso_il": "2026-11-04",
                                      "strategie": [{"slug": "dpb", "micro": 2}]}, "DPB da solo", "mario", 0)
    gp = verifica_book.calcola(conn, "obo", "lucidflex_50k")
    assert gp["opzioni"]["book"] == [{"slug": "dpb", "report_id": dpb, "micro": 2}] and gp["opzioni"]["book_versione"] == 1 and gp["opzioni"]["oos_report_id"] == oos
    m = gp["metriche"]["book"]
    assert (gp["esito"], gp["via"], m["delta_iid_pp"], m["delta_contiguo_pp"], m["giornata_peggiore"]) == \
        ("passa", "book", 2.9, 7.0, -1101.0)   # feriali (8/12/2026); il verdetto storico, a soli giorni con trade: 2.9 e 6.5
    assert gp["metriche"]["via_a"] is False and gp["metriche"]["trade_peggiore_ok"]
    assert gp["prop_eval_versione"] == 1 and gp["avvisi"] == []
    assert "SOGLIE DI verifica_prop" in gp["output"] and "alza il pass rate del book" in gp["output"]
    assert ingressi.prove(conn, "prop") == []                               # niente scritto: solo il calcolo
    assert set(st.stato(conn, "obo")["verdetti"]) == {"s1", "is", "oos"}    # la prova non è un verdetto


def _dpb_nel_libro(conn, ids):
    dpb_oos = MC / "DriftPullback" / "reports" / "DPB_S5_OOS_2025-2026.xlsx"
    if not archivio.esiste(dpb_oos):
        pytest.skip("manca l'OOS di DriftPullback")
    st.crea(conn, "dpb", "DriftPullback", "user", "intraday", "NQ")
    st.scrivi_documento(conn, "dpb", "spec", "regole", "agente")
    st.blocca_spec(conn, "dpb", 1)
    aiuti.revisione(conn, "dpb")
    st.carica_report(conn, "dpb", "oos", 1, dpb_oos.name, ridata(dpb_oos), "mario")
    _costruisci(conn, ids)
    impostazioni.salva(conn, "book", {"prop": "lucidflex_50k", "deciso_il": "2026-11-04",
                                      "strategie": [{"slug": "dpb", "micro": 2}]}, "DPB da solo", "mario", 0)


def test_via_a_come_checklist_con_le_soglie_del_lab(obo):
    """La via A è sempre visibile: IS e OOS contro verifica_prop, trade peggiore contro il suo massimo. Senza IS e OOS
    giudicati non c'è, e dice cosa manca. Nessun valore scritto nel codice: i nomi dei criteri portano le soglie."""
    conn, ids = obo
    a = verifica_book.via_a(conn, "obo")
    assert a["disponibile"] is False and a["mancano"] == ["IS", "OOS"] and a["is"] is None
    _costruisci(conn, ids)
    a = verifica_book.via_a(conn, "obo")
    vp = impostazioni.ultima(conn, "verifica_prop")["corpo"]
    assert a["disponibile"] and a["verifica_versione"] == 1
    crit = {c["id"]: c for c in a["is"]["criteri"]}
    assert crit["t"]["nome"].startswith("t >= ") and crit["t"]["valore"] > 0 and set(crit) == {"t", "wr", "rr"}
    assert crit["wr"]["ok"] is False and crit["rr"]["ok"] is False and a["via_a"] is False   # WR 53,8% e R:R 1,45
    assert [c["id"] for c in a["oos"]["criteri"]][:3] == ["t", "wr", "rr"]
    assert a["trade_peggiore"]["max"] == vp["trade_peggiore_per_micro_max"]
    assert a["trade_peggiore"]["ok"] == (a["trade_peggiore"]["valore"] <= a["trade_peggiore"]["max"])


def test_misura_contro_il_book_conta_e_inverte(obo):
    """Il gate marginale contro il book di una prop, solo informativo: gli stessi numeri del golden, una riga per
    misura (il contatore è per strategia + prop + versione del book), e se la strategia è già nel book la misura è
    inversa: book senza di lei contro book con lei, stessi numeri. Nessuna prova, nessuno stato, nessun verdetto."""
    conn, ids = obo
    with pytest.raises(st.Rifiutata, match="nessun book per lucidflex_50k"):
        verifica_book.misura(conn, "obo", "lucidflex_50k", "mario")
    _dpb_nel_libro(conn, ids)
    assert verifica_book.misure(conn, "obo") == [
        {"prop": "lucidflex_50k", "nome": "LucidFlex 50k DLL 40%", "book_versione": 1, "nel_book": False, "volte": 0,
         "volte_tutte_le_versioni": 0, "ultima": None}]
    r = verifica_book.misura(conn, "obo", "lucidflex_50k", "mario")
    assert (r["esito"], r["inversa"], r["volte"], r["book_versione"]) == ("passa", False, 1, 1)
    assert (r["delta_iid_pp"], r["delta_contiguo_pp"], r["giornata_peggiore"]) == (2.9, 7.0, -1101.0)
    assert set(r["probabilita"]) == {"senza", "con"} and set(r["probabilita"]["con"]) == {"iid", "contiguo"}
    # le probabilità sono stampate a un decimale: la loro differenza può scostarsi dal delta per arrotondamento
    assert r["probabilita"]["con"]["iid"] - r["probabilita"]["senza"]["iid"] == pytest.approx(r["delta_iid_pp"], abs=0.11)
    assert r["n_sim"] == impostazioni.ultima(conn, "verifica_prop")["corpo"]["gate_marginale"]["n_sim"] and r["dll"] > 0
    assert all("ok" in c for c in r["criteri"]) and r["criteri"][-1]["nome"].startswith("trade peggiore")
    assert verifica_book.misura(conn, "obo", "lucidflex_50k", "mario")["volte"] == 2
    # una versione nuova del book riparte da zero, la storia resta
    impostazioni.salva(conn, "book", {"prop": "lucidflex_50k", "deciso_il": "2026-12-01",
                                      "strategie": [{"slug": "dpb", "micro": 2}, {"slug": "obo", "micro": 1}]},
                       "OBO dentro", "mario", 1)
    m = verifica_book.misure(conn, "obo", "lucidflex_50k")[0]
    assert (m["book_versione"], m["nel_book"], m["volte"], m["volte_tutte_le_versioni"]) == (2, True, 0, 2)
    assert m["ultima"] is None                       # l'ultima è quella contro il book in vigore, che è nuovo
    inv = verifica_book.misura(conn, "obo", "lucidflex_50k", "mario")
    assert (inv["inversa"], inv["volte"], inv["book_versione"], inv["micro"]) == (True, 1, 2, 1.0)
    assert [b["slug"] for b in inv["book"]] == ["dpb"]
    assert (inv["delta_iid_pp"], inv["delta_contiguo_pp"]) == (2.9, 7.0)
    assert ingressi.prove(conn, "prop") == [] and set(st.stato(conn, "obo")["verdetti"]) == {"s1", "is", "oos"}
    assert catena.verifica(conn, "registro")["ok"] and impostazioni.verifica(conn, "book")["ok"]


def test_misura_inversa_serve_un_altro_nel_book(obo):
    conn, ids = obo
    _costruisci(conn, ids)
    impostazioni.salva(conn, "book", {"prop": "lucidflex_50k", "deciso_il": "2026-11-04",
                                      "strategie": [{"slug": "obo", "micro": 1}]}, "OBO solo", "mario", 0)
    with pytest.raises(st.Rifiutata, match="unica del book"):
        verifica_book.misura(conn, "obo", "lucidflex_50k", "mario")
    assert verifica_book.misure(conn, "obo")[0]["volte"] == 0


def test_api_verifica_e_misura_book(obo, db_url, monkeypatch):
    from fastapi.testclient import TestClient
    conn, ids = obo
    _dpb_nel_libro(conn, ids)
    for k, v in (("DATABASE_URL", db_url), ("LAB_TOKEN_MARIO", "m" * 32), ("LAB_TOKEN_AGENTE", "a" * 32), ("LAB_WORKER", "0")):
        monkeypatch.setenv(k, v)
    from lab.api import app
    hm, ha = {"Authorization": "Bearer " + "m" * 32}, {"Authorization": "Bearer " + "a" * 32}
    with TestClient(app) as c:
        assert c.get("/api/strategie/obo/verifica-book", headers=ha).status_code == 403
        assert c.post("/api/strategie/obo/misura-book", json={"prop": "lucidflex_50k"}, headers=ha).status_code == 403
        assert c.get("/api/strategie/nessuna/verifica-book", headers=hm).status_code == 404
        g = c.get("/api/strategie/obo/verifica-book", headers=hm).json()
        assert g["via_a"]["via_a"] is False and g["book"][0]["volte"] == 0
        assert c.post("/api/strategie/obo/misura-book", json={"prop": "apex_50k_eod"}, headers=hm).status_code == 422
        r = c.post("/api/strategie/obo/misura-book", json={"prop": "lucidflex_50k"}, headers=hm)
        assert r.status_code == 201 and r.json()["volte"] == 1 and r.json()["esito"] == "passa"
        g = c.get("/api/strategie/obo/verifica-book", headers=hm).json()
        assert g["book"][0]["volte"] == 1 and g["book"][0]["ultima"]["delta_iid_pp"] == 2.9


def test_dal_motore_s1_is_oos_e_replica(conn, tmp_path, monkeypatch):
    """Tutto col motore su dati sintetici con deriva al rialzo: s1, is, l'OOS come passo di pipeline, la replica."""
    from lab import run
    from lab.tests.test_run import MOTORE, STRATEGIA, scrivi_csv
    from lab.tests.test_strategie import xlsx
    monkeypatch.setenv("LAB_DATI", str(tmp_path / "dati"))
    monkeypatch.delenv("DATALAKE_URL", raising=False)
    scrivi_csv(tmp_path / "dati" / "multicharts" / "NQ_1min.csv", giorni=165, dal=dt.date(2024, 8, 1), deriva=0.05)
    semina(conn, TRADING_LAB)
    st.crea(conn, "sintetica", "Sintetica", "user", "intraday", "NQ")
    st.scrivi_documento(conn, "sintetica", "spec", "## Pre-registrazione\nvia: B\nk-varianti: 1\n", "agente")
    st.blocca_spec(conn, "sintetica", 1)
    st.carica_codice(conn, "sintetica", "python", STRATEGIA, "s.py", 1, "agente", MOTORE)
    run.chiedi(conn, "sintetica", "meccanica", "agente")             # quella vera, con il troncamento
    assert run.esegui_prossima(conn)["metriche"]["troncamento"]["esito"] == "passa"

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
    with pytest.raises(st.Rifiutata, match="manca la revisione critica"):
        run.chiedi(conn, "sintetica", "oos", "giudice")
    # il codice cambia dopo l'IS giudicato: l'IS del vecchio non apre l'OOS, né dal motore né da MultiCharts
    st.carica_codice(conn, "sintetica", "python", STRATEGIA + "\n# v2\n", "s.py", 1, "agente", MOTORE)
    aiuti.meccanica(conn, "sintetica")
    aiuti.revisione(conn, "sintetica")
    with pytest.raises(st.Rifiutata, match="run `is` fatta sul codice python v2"):
        run.chiedi(conn, "sintetica", "oos", "giudice")
    ora = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    tr = [(dt.datetime(2025, 2, 3, 9, 30), 1.0, dt.datetime(2025, 2, 3, 10, 0), 2.0, 20.0)]
    with pytest.raises(st.Rifiutata, match="run `is` fatta sul codice python v2"):
        st.carica_report(conn, "sintetica", "oos", 1, "prima.xlsx", xlsx(tr, export=ora), "mario")
    gira("is")                                                       # il verdetto scritto resta: non se ne fa un altro
    fo = gira("oos", "giudice")
    assert fo["dal"] == "2025-01-01"
    with pytest.raises(st.Doppione, match="una volta sola"):
        run.chiedi(conn, "sintetica", "oos", "mario")
    go = vd.giudica(conn, "sintetica", "oos", fo["report_ids"][0], "giudice")
    assert "replica in MultiCharts" in " ".join(go["avvisi"])
    vd.verbale(conn, go["id"], "giudice")
    assert st.stato(conn, "sintetica")["passo"] == "oos"              # costruita: dove gira lo dicono Prop e Live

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
