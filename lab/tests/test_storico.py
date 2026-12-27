"""Fase 8: lo storico di lab.py nel Lab, sui file veri di multicharts (si salta se non ci sono)."""
import datetime as dt

import pytest

from lab import catena, impostazioni, run, storico, verifica_book
from lab.tests import aiuti
from lab import strategie as st
from lab import verdetti as vd
from lab.importa import leggi
from lab import archivio
from lab.semina import TRADING_LAB, semina
from lab.tests.conftest import RESEARCH
from lab.tests.test_verdetti import OBO, ridata

pytestmark = pytest.mark.skipif(not storico.PIPELINE.exists() or not (RESEARCH / "trials.jsonl").exists()
                                or not archivio.disponibile(),
                                reason="servono multicharts e research-engine accanto a backtest-engine")


def _prepara(conn):
    semina(conn, TRADING_LAB)
    catena.importa(conn, "registro", leggi(RESEARCH / "trials.jsonl"))
    st.allinea(conn)


def test_il_piano_copre_tutta_la_pipeline():
    pl = storico.piano()
    assert len(pl) == 23 and set(storico.FUORI) == {"Evento macro"}
    # ogni file di reports/ e verdicts/ va in un posto solo
    visti = [f for p in pl.values() for f in [x for x, _ in p["report"]] + [x for x, _ in p["fuori"]]]
    assert len(visti) == len(set(visti))
    vb, vb8 = pl["vaultbreak"], pl["vaultbreak_v8"]
    assert {f.name for f, _ in vb8["report"]} == {"VB8_S1_100gg.xlsx", "VB8_S1_100gg_x10.xlsx",
                                                   "VB8_S2_IS_2020-2024.xlsx", "VB8_S5_OOS_2025-2026.xlsx"}
    assert not any(f.name.startswith("VB8_") for f, _ in vb["report"])
    assert ("VWAP_S4_stopmode2_100gg.xlsx", "s1") in {(f.name, x) for f, x in pl["vwap_pullback"]["report"]}
    motivi = {f.name: m for f, m in pl["nq_first5"]["fuori"]}
    assert motivi["F5_S1_C_stop200_x1_BUG.xlsx"].startswith("run con il bug")
    assert pl["drift_pullback"]["verdetti"] == {"s1": "passa", "is": "passa", "oos": "passa"}
    # gli IS fuori pre-registrazione restano report (il k li conta); le copie identiche restano fuori
    assert {f.name for f, x in pl["orb_breakout_es"]["report"] if x == "is"} == {
        "ORB_ES_S2_IS_long.xlsx", "ORB_ES_S2_IS_longshort_fuori-preregistrazione.xlsx",
        "ORB_ES_S2_IS_short_fuori-preregistrazione.xlsx"}
    copie = {f.name: m for f, m in pl["overnight_bias_orb"]["fuori"] if m.startswith("copia identica")}
    assert copie == {"OBO_S1_x1.xlsx": "copia identica di OBO_S1_100gg.xlsx"}


def test_import_stato_archivio_e_book(conn):
    _prepara(conn)
    righe = storico.importa(conn, storico.piano())
    assert sum("importata" in r for r in righe) == 23
    assert all(catena.verifica(conn, k)["ok"] for k in catena.CATENE)
    assert all("già nel Lab" in r for r in storico.importa(conn, storico.piano()))      # si rilancia: niente

    stati = {s["slug"]: s for s in st.elenco(conn)}
    # dal 02/12/2026 niente stato di giudizio: le vive sono vive, le DEBUNKED di lab.py sono uccise (da lab.py)
    assert all(stati[x]["uccisa"] is None for x in ("drift_pullback", "overnight_bias_orb", "vaultbreak_v8"))
    assert stati["vaultbreak_v8"]["madre"] == "vaultbreak" and "stato" not in stati["vaultbreak_v8"]
    assert stati["first5_preopen"]["uccisa"]["passo"] == "book" and stati["first5_preopen"]["uccisa"]["da"] == "lab.py"
    assert stati["orb_breakout_es"]["uccisa"]["passo"] == "is" and stati["orb_breakout_es"]["cimitero"] == "is"
    assert stati["drift_pullback"]["storico"]["stadi"]["8"] == "run"
    # Monday Long è viva, nel registro, figlia dell'idea uccisa alla misura
    ml = stati["monday_long_mc"]
    assert (ml["catena"], ml["passo"], ml["uccisa"], ml["madre"], ml["storico"]) == ("registro", "codice", None, "monday_long", None)
    assert st.documento(conn, "monday_long_mc", "spec")["bloccata_il"]
    assert st.codice(conn, "monday_long_mc", "python")["nome_file"] == "monday_long.py"

    # la SPEC, il codice, i report con i trade; niente log, README e verbali
    ind = st.indice(conn, "drift_pullback")
    assert [c["nome_file"] for c in ind["codice"]["easylanguage"]] == ["DriftPullback.txt", "DriftPullback_v21.txt"]
    assert ind["codice"]["python"][0]["nome_file"] == "dpb.py"
    oos_dpb = next(r for r in ind["report"] if r["fase"] == "oos")
    assert oos_dpb["importato"] and st.report(conn, oos_dpb["id"], con_trade=False)["n_trade"] == 1439
    assert set(ind) == {"documenti", "codice", "report"} and set(ind["documenti"]) == {"spec"}
    # i numeri del report rappresentativo: quelli che lab.py aveva scritto
    rapp = st.rappresentativi(conn, "drift_pullback", st.eventi(conn, "drift_pullback"))
    assert rapp["oos"] == oos_dpb["id"]
    from lab import numeri
    m_is, m_oos = numeri.di_report(conn, rapp["is"]), numeri.di_report(conn, rapp["oos"])
    assert (m_is["n"], round(m_is["win"], 3), m_is["t"]) == (3499, 0.635, 3.01)
    assert (m_oos["n"], round(m_oos["win"], 3), m_oos["t"], m_oos["max_dd"]) == (1439, 0.645, 1.86, 38125.0)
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
    aiuti.revisione(conn, "obo")                       # il report OOS di MultiCharts la vuole (lab/cancelli.py)
    ids = {n: st.carica_report(conn, "obo", f, 1, n, ridata(OBO / "reports" / n), "mario")["id"]
           for n, f in (("OBO_S1_100gg.xlsx", "s1"), ("OBO_S1_100gg_x10.xlsx", "s1"),
                        ("OBO_S2_IS_2020-2024.xlsx", "is"), ("OBO_S5_OOS_2025-2026.xlsx", "oos"))}
    for fase, rep, kw in (("s1", ids["OBO_S1_100gg.xlsx"], {"report_x10_id": ids["OBO_S1_100gg_x10.xlsx"],
                                                           "entrata": "0900-1215", "max_giorno": 4, "flat": True}),
                          ("is", ids["OBO_S2_IS_2020-2024.xlsx"], {}), ("oos", ids["OBO_S5_OOS_2025-2026.xlsx"], {})):
        vd.verbale(conn, vd.giudica(conn, "obo", fase, rep, "giudice", **kw)["id"], "giudice")
    impostazioni.salva(conn, "book", {"prop": "lucidflex_50k", "deciso_il": "2026-11-04",
                                      "strategie": [{"slug": "drift_pullback", "micro": 2}]}, "DPB", "mario", 0)
    gb = verifica_book.calcola(conn, "obo", "lucidflex_50k")
    assert gb["opzioni"]["book"][0]["report_id"] == oos_dpb["id"]
    m = gb["metriche"]["book"]
    assert (gb["esito"], gb["via"], m["delta_iid_pp"], m["delta_contiguo_pp"], m["giornata_peggiore"]) == \
        ("passa", "book", 2.9, 7.0, -1101.0)   # feriali (8/12/2026) e costi veri (22/12/2026, era 3.2, 6.7, -1104)
    print(f"k trend_following = {k_tf}")
    es = [r["id"] for r in st.indice(conn, "orb_breakout_es")["report"] if r["fase"] == "is"]
    assert len(es) == 3 and vd.k_famiglia(conn, "orb_breakout_es", es[0]) >= 3


def test_i_numeri_li_vedono_mario_e_il_giudice(db_url, monkeypatch, conn):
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
        assert m["uccisa"] is None and m["storico"]["stadi"]["8"] == "run" and "allegati" not in m
        assert m["numeri"]["oos"]["n"] == 1439 and all("numeri" in x for x in m["report"])
        el = c.get("/api/strategie", headers=h(GIUDICE)).json()["strategie"]
        assert next(x for x in el if x["slug"] == "drift_pullback")["numeri"]["is"]["t"] == 3.01
        a = c.get("/api/strategie/drift_pullback", headers=h(AGENTE)).json()
        assert a["report"] is None and a["numeri"] is None
        assert all(x["numeri"] is None for x in c.get("/api/strategie", headers=h(AGENTE)).json()["strategie"])
        voce = next(e for e in a["cronologia"] if e["kind"] == "importata")
        assert set(voce) <= {"seq", "ts", "kind", "idea", "catena"}
        assert c.get("/api/verifica", headers=h(MARIO)).json()["ok"]


def test_python_del_motore_su_una_strategia_dello_storico(conn, monkeypatch):
    """L'eccezione stretta: il python entra solo se replica i report MC rappresentativi (IS, e OOS se c'è); tutto il
    resto resta chiuso."""
    from lab import python_storico as ps
    from lab.tests.test_run import MOTORE, STRATEGIA
    _prepara(conn)
    storico.importa(conn, storico.piano())
    slug = "vaultbreak_v8"
    reps = {r["nome_file"]: r for r in ps._report_mc(conn, slug)}
    assert set(reps) == {"VB8_S2_IS_2020-2024.xlsx", "VB8_S5_OOS_2025-2026.xlsx"}      # niente s1 né x10

    def finto(scegli):                   # il motore "ritrova" i trade scelti del report che sta replicando
        def in_processo(req, simbolo, prefisso):
            r = next(x for x in reps.values() if x["trade"][0]["t_in"][:10] == req["dal"])
            return {"ok": True, "trade": scegli([t for t in r["trade"] if t["t_out"]])}, None, []
        return in_processo

    for scegli, motivo in ((lambda tr: tr[::2], "50.0% dei trade"),               # meta' dei trade
                           (lambda tr: tr[:len(tr) // 2], "si ferma al")):         # si ferma a meta' periodo
        monkeypatch.setattr(run, "in_processo", finto(scegli))
        with pytest.raises(st.Rifiutata, match=f"la replica non torna.*{motivo}"):
            ps.attacca(conn, slug, STRATEGIA, "prova.py", MOTORE)
    with pytest.raises(st.NonTrovata):                                              # niente scritto
        st.codice(conn, slug, "python")
    with pytest.raises(st.Rifiutata, match="non è nello storico"):
        ps.prova(conn, "monday_long", STRATEGIA, MOTORE)
    with pytest.raises(st.Rifiutata, match="è nello storico"):                     # la via normale resta chiusa
        st.carica_codice(conn, slug, "python", STRATEGIA, "prova.py", 1, "mario", MOTORE)

    def chiude_prima(tr):                # MC tiene l'ultimo trade alla sessione dopo, il motore intraday no
        tr = [dict(t) for t in tr]
        tr[-1]["t_out"] = tr[-1]["t_in"]
        return tr
    monkeypatch.setattr(run, "in_processo", finto(chiude_prima))
    assert all(r["copre_tutto"] for r in ps.prova(conn, slug, STRATEGIA, MOTORE))

    monkeypatch.setattr(run, "in_processo", finto(lambda tr: tr))
    k = ps.attacca(conn, slug, STRATEGIA, "prova.py", MOTORE)
    assert (k["versione"], k["autore"], k["doc_tipo"], k["doc_versione"]) == (1, "storico", "spec", 1)
    ev = [e for e in st.eventi(conn, slug) if e["kind"] == "codice" and e.get("eccezione")]
    assert len(ev) == 1 and {r["nome_file"] for r in ev[0]["replica"]} == set(reps)
    assert all(r["ok"] and r["quota"] == 1.0 for r in ev[0]["replica"])
    assert catena.verifica(conn, "storico")["ok"]

    # dal 15/12/2026: una variante sola (i rappresentativi) e l'IS da solo se l'OOS non c'è
    assert [r["nome_file"] for r in ps._report_mc(conn, "nq_first5")] == ["F5_S2_IS_base.xlsx"]   # 6 IS, 0 OOS
    assert [r["nome_file"] for r in ps._report_mc(conn, "vwap_pullback")] == \
        ["VWAP_S2_IS_filtrata.xlsx", "VWAP_S5_OOS_filtrata_2025-2026.xlsx"]
    with pytest.raises(st.Rifiutata, match="almeno il report MultiCharts IS"):
        ps.prova(conn, "vwap_fade", STRATEGIA, MOTORE)                               # nessun report

    # chi tiene la notte: il motore gira 10 giorni oltre la fine del report, il confronto taglia alla fine
    visti = []
    def guarda(req, simbolo, prefisso):
        visti.append((req["al"], req["motore"].get("notte", False)))
        r = next(x for x in reps.values() if x["trade"][0]["t_in"][:10] == req["dal"])
        return {"ok": True, "trade": [t for t in r["trade"] if t["t_out"]]}, None, []
    monkeypatch.setattr(run, "in_processo", guarda)
    ps.prova(conn, slug, STRATEGIA, MOTORE)
    ps.prova(conn, slug, STRATEGIA, dict(MOTORE, notte=True))
    fine = {r["nome_file"]: [t for t in r["trade"] if t["t_out"]][-1]["t_out"][:10] for r in reps.values()}
    assert [a for a, n in visti if not n] == sorted(fine.values())
    assert [a for a, n in visti if n] == [(dt.date.fromisoformat(f) + dt.timedelta(days=10)).isoformat()
                                         for f in sorted(fine.values())]
