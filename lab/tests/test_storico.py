"""Fase 8: lo storico di lab.py nel Lab, sui file veri di multicharts (si salta se non ci sono)."""
import pytest

from lab import catena, run, storico
from lab import strategie as st
from lab import verdetti as vd
from lab.importa import leggi
from lab.semina import TRADING_LAB, semina
from lab.tests.conftest import RESEARCH
from lab.tests.test_verdetti import OBO, ridata

pytestmark = pytest.mark.skipif(not storico.PIPELINE.exists() or not (RESEARCH / "trials.jsonl").exists(),
                                reason="servono multicharts e research-engine accanto a backtest-engine")


def _prepara(conn):
    semina(conn, TRADING_LAB)
    catena.importa(conn, "registro", leggi(RESEARCH / "trials.jsonl"))
    st.allinea(conn)


def test_il_piano_copre_tutta_la_pipeline():
    pl = storico.piano()
    assert len(pl) == 22 and set(storico.FUORI) == {"Evento macro"}
    # ogni file di reports/ e verdicts/ va in un posto solo
    visti = [f for p in pl.values() for f in [x for x, _ in p["report"]] + [x for x, _ in p["allegati"]]]
    assert len(visti) == len(set(visti))
    vb, vb8 = pl["vaultbreak"], pl["vaultbreak_v8"]
    assert {f.name for f, _ in vb8["report"]} == {"VB8_S1_100gg.xlsx", "VB8_S1_100gg_x10.xlsx",
                                                   "VB8_S2_IS_2020-2024.xlsx", "VB8_S5_OOS_2025-2026.xlsx"}
    assert not any(f.name.startswith("VB8_") for f, _ in vb["report"])
    assert ("VWAP_S4_stopmode2_100gg.xlsx", "s1") in {(f.name, x) for f, x in pl["vwap_pullback"]["report"]}
    motivi = {f.name: m for f, m in pl["nq_first5"]["allegati"]}
    assert motivi["F5_S1_C_stop200_x1_BUG.xlsx"].startswith("run con il bug")
    assert pl["drift_pullback"]["verdetti"] == {"s1": "passa", "is": "passa", "oos": "passa"}
    # gli IS fuori pre-registrazione restano report (il k li conta); le copie identiche vanno negli allegati
    assert {f.name for f, x in pl["orb_breakout_es"]["report"] if x == "is"} == {
        "ORB_ES_S2_IS_long.xlsx", "ORB_ES_S2_IS_longshort_fuori-preregistrazione.xlsx",
        "ORB_ES_S2_IS_short_fuori-preregistrazione.xlsx"}
    copie = {f.name: m for f, m in pl["overnight_bias_orb"]["allegati"] if m.startswith("copia identica")}
    assert copie == {"OBO_S1_x1.xlsx": "copia identica di OBO_S1_100gg.xlsx"}


def test_import_stato_archivio_e_book(conn):
    _prepara(conn)
    righe = storico.importa(conn, storico.piano())
    assert sum("importata" in r for r in righe) == 22
    assert all(catena.verifica(conn, k)["ok"] for k in catena.CATENE)
    assert all("già nel Lab" in r for r in storico.importa(conn, storico.piano()))      # si rilancia: niente

    stati = {s["slug"]: s for s in st.elenco(conn)}
    assert stati["drift_pullback"]["stato"] == "LIVE" and stati["overnight_bias_orb"]["stato"] == "LIVE"
    assert stati["vaultbreak_v8"]["stato"] == "VALIDATED" and stati["vaultbreak_v8"]["madre"] == "vaultbreak"
    assert stati["first5_preopen"]["stato"] == "DEBUNKED" and stati["first5_preopen"]["cimitero"] == "book"
    assert stati["orb_breakout_es"]["stato"] == "DEBUNKED" and stati["orb_breakout_es"]["cimitero"] == "is"
    assert stati["drift_pullback"]["storico"]["stadi"]["8"] == "run"
    # Monday Long è viva, nel registro, figlia dell'idea uccisa alla misura
    ml = stati["monday_long_mc"]
    assert (ml["catena"], ml["stato"], ml["madre"], ml["storico"]) == ("registro", "TESTING", "monday_long", None)
    assert st.documento(conn, "monday_long_mc", "spec")["bloccata_il"]
    assert st.codice(conn, "monday_long_mc", "python")["nome_file"] == "monday_long.py"
    assert "Monday Long (storico di lab.py)" in st.documento(conn, "monday_long_mc", "storico")["testo"]

    # i documenti, il codice, i report con i trade, gli allegati
    ind = st.indice(conn, "drift_pullback")
    assert [c["nome_file"] for c in ind["codice"]["easylanguage"]] == ["DriftPullback.txt", "DriftPullback_v21.txt"]
    assert ind["codice"]["python"][0]["nome_file"] == "dpb.py"
    oos_dpb = next(r for r in ind["report"] if r["fase"] == "oos")
    assert oos_dpb["importato"] and st.report(conn, oos_dpb["id"], con_trade=False)["n_trade"] == 1439
    assert {a["nome_file"] for a in ind["allegati"]} >= {"DPB_S1_drift_log.txt", "README_DPB.md"}
    assert "**VIVA e passata al gate economico.**" in st.documento(conn, "drift_pullback", "storico")["testo"]
    vb = st.indice(conn, "vaultbreak")["report"]
    assert sum(r["fase"] == "oos" for r in vb) == 2              # base e MaxTrades1: lo storico li tiene tutti e due

    # archivio: niente di nuovo, tranne note e uccisione
    for f in (lambda: st.scrivi_documento(conn, "vaultbreak", "spec", "x", "agente"),
              lambda: st.blocca_spec(conn, "vaultbreak", 1),
              lambda: st.carica_codice(conn, "vaultbreak", "easylanguage", "x", "x.txt", 1, "agente"),
              lambda: run.chiedi(conn, "drift_pullback", "misura", "mario"),
              lambda: vd.giudica(conn, "overnight_bias_orb", "oos", next(r["id"] for r in st.indice(
                  conn, "overnight_bias_orb")["report"] if r["fase"] == "oos"), "giudice")):
        with pytest.raises(st.Rifiutata, match="storico di lab.py"):
            f()
    with pytest.raises(st.Rifiutata, match="catena storico"):
        st.crea(conn, "nuova", "x", "user", "intraday", "NQ", catena_="storico")
    st.annota(conn, "vaultbreak", "rilette le note", "mario")

    # il k della famiglia conta le varianti IS dello storico; l'OOS visto dalle sorelle avvisa
    st.crea(conn, "vwap_nuova", "VWAP Pullback, variante", "user", "intraday", "NQ", madre="vwap_pullback_adx")
    assert set(vd.famiglia(conn, "vwap_nuova")) == {"vwap_pullback", "vwap_pullback_adx", "vwap_nuova"}
    is_vwap = [r["id"] for r in st.indice(conn, "vwap_pullback")["report"] if r["fase"] == "is"]
    assert vd.k_famiglia(conn, "vwap_pullback", is_vwap[0]) >= 3
    tf = [r["id"] for r in st.indice(conn, "trend_following")["report"] if r["fase"] == "is"]
    k_tf = vd.k_famiglia(conn, "trend_following", tf[0])
    assert k_tf >= 2                     # lab.py usava k = 4 (4 strumenti): Symbol Name non è un input

    # il book di riferimento è l'OOS importato di DriftPullback: lo stesso verdetto del golden di test_verdetti
    st.crea(conn, "obo", "Overnight Bias ORB", "user", "intraday", "NQ")
    st.scrivi_documento(conn, "obo", "spec", (OBO / "SPEC.md").read_text(encoding="utf8"), "agente")
    st.blocca_spec(conn, "obo", 1)
    ids = {n: st.carica_report(conn, "obo", f, 1, n, ridata(OBO / "reports" / n), "mario")["id"]
           for n, f in (("OBO_S1_100gg.xlsx", "s1"), ("OBO_S1_100gg_x10.xlsx", "s1"),
                        ("OBO_S2_IS_2020-2024.xlsx", "is"), ("OBO_S5_OOS_2025-2026.xlsx", "oos"))}
    for fase, rep, kw in (("s1", ids["OBO_S1_100gg.xlsx"], {"report_x10_id": ids["OBO_S1_100gg_x10.xlsx"],
                                                           "entrata": "0900-1215", "max_giorno": 4, "flat": True}),
                          ("is", ids["OBO_S2_IS_2020-2024.xlsx"], {}), ("oos", ids["OBO_S5_OOS_2025-2026.xlsx"], {})):
        vd.verbale(conn, vd.giudica(conn, "obo", fase, rep, "giudice", **kw)["id"], "giudice")
    gb = vd.giudica_book(conn, "obo", ids["OBO_S5_OOS_2025-2026.xlsx"], 1,
                         [{"report_id": oos_dpb["id"], "micro": 2}], "giudice")
    m = gb["metriche"]
    assert (gb["esito_script"], m["delta_iid_pp"], m["delta_contiguo_pp"], m["giornata_peggiore"]) == \
        ("passa", 2.9, 6.5, -1104.0)
    print(f"k trend_following = {k_tf}")
    es = [r["id"] for r in st.indice(conn, "orb_breakout_es")["report"] if r["fase"] == "is"]
    assert len(es) == 3 and vd.k_famiglia(conn, "orb_breakout_es", es[0]) >= 3


def test_agente_non_vede_lo_storico(db_url, monkeypatch, conn):
    from fastapi.testclient import TestClient

    from lab.tests.test_api import AGENTE, GIUDICE, MARIO, h
    _prepara(conn)
    solo = [v for v in storico.MANIFESTO if v.slug == "drift_pullback"]
    storico.importa(conn, storico.piano(solo))
    for k, v in {"DATABASE_URL": db_url, "LAB_TOKEN_MARIO": MARIO, "LAB_TOKEN_AGENTE": AGENTE,
                 "LAB_TOKEN_GIUDICE": GIUDICE, "LAB_WORKER": "0"}.items():
        monkeypatch.setenv(k, v)
    from lab.api import app
    with TestClient(app) as c:
        m = c.get("/api/strategie/drift_pullback", headers=h(MARIO)).json()
        assert m["stato"] == "LIVE" and m["storico"]["stadi"]["8"] == "run" and "storico" in m["documenti"]
        aid = m["allegati"][0]["id"]
        assert c.get(f"/api/allegati/{aid}", headers=h(GIUDICE)).status_code == 200
        a = c.get("/api/strategie/drift_pullback", headers=h(AGENTE)).json()
        assert a["allegati"] is None and a["report"] is None and "storico" not in a["documenti"]
        assert c.get(f"/api/allegati/{aid}", headers=h(AGENTE)).status_code == 403
        assert c.get("/api/strategie/drift_pullback/documenti/storico", headers=h(AGENTE)).status_code == 403
        voce = next(e for e in a["cronologia"] if e["kind"] == "importata")
        assert set(voce) <= {"seq", "ts", "kind", "idea", "catena"}
        # cerca: Mario trova nello storico, l'agente no (i numeri stanno lì)
        assert any("storico" in x["trovato_in"] for x in c.get("/api/cerca?q=controintuitiva", headers=h(MARIO)).json()["risultati"])
        assert not c.get("/api/cerca?q=controintuitiva", headers=h(AGENTE)).json()["risultati"]
        assert c.get("/api/verifica", headers=h(MARIO)).json()["ok"]
