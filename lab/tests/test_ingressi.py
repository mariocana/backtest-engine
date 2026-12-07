"""Le destinazioni (02/12/2026): lo stato di ogni versione per la prop (e il live), la prova d'ingresso contro il
book in vigore, le esclusioni, il contatore delle simulazioni e il blocco morbido sul book."""
import pytest
from fastapi.testclient import TestClient

from lab import archivio
from lab import catena, impostazioni, ingressi, simulatore, storico
from lab.semina import TRADING_LAB, semina
from lab.strategie import Doppione, NonTrovata, Rifiutata

pytestmark = pytest.mark.skipif(not archivio.disponibile(),
                                reason="servono i report di multicharts/strategies (sul disco o nel Lab)")
M, A = "m" * 32, "a" * 32
SLUG = ("vaultbreak", "vaultbreak_v8", "gold_asian_range", "gold_asian_range_pct1", "drift_pullback",
        "overnight_bias_orb")


@pytest.fixture
def lab(conn):
    semina(conn, TRADING_LAB)
    storico.importa(conn, storico.piano([v for v in storico.MANIFESTO if v.slug in SLUG]))
    storico.versioni_e_book(conn)
    return conn


def stati(conn, dest="prop"):
    return {v["slug"]: v["stato"] for v in ingressi.versioni(conn, dest)["versioni"]}


def test_stati_prova_esclusione_e_blocco_morbido(lab):
    st = stati(lab)
    assert {st[s] for s in ("drift_pullback", "gold_asian_range_pct1", "overnight_bias_orb")} == {"attiva"}
    # il gate marginale di lab.py è una prova d'ingresso storica: non è contro il book in vigore, va riprovata
    assert st["vaultbreak_v8"] == "da riprovare"
    v8 = next(v for v in ingressi.versioni(lab, "prop")["versioni"] if v["slug"] == "vaultbreak_v8")
    u = v8["ultima_prova"]
    assert v8["simulazioni"] == 0 and u["storico"] and u["esito"] == "passa" and u["book_versione"] is None
    assert {p["slug"] for p in ingressi.prove(lab, "prop")} >= {"vaultbreak_v8", "gold_asian_range_pct1",
                                                                 "overnight_bias_orb"}
    assert storico.prove_storiche(lab) == []                                # si può rilanciare
    assert all(catena.verifica(lab, c)["ok"] for c in ("storico", "registro"))

    # il contatore: le simulazioni restano libere, ma si contano
    simulatore.chiedi(lab, {"strategie": [{"slug": "vaultbreak_v8"}, {"slug": "drift_pullback"}], "micro": [[1, 1]]},
                      "mario")
    assert ingressi.simulazioni_con(lab, "vaultbreak_v8") == 1 and ingressi.simulazioni_con(lab, "vaultbreak") == 0

    with pytest.raises(Rifiutata, match="già nel book"):
        ingressi.prova_ingresso(lab, "prop", "drift_pullback", "mario")
    p = ingressi.prova_ingresso(lab, "prop", "vaultbreak_v8", "mario")
    assert p["book_versione"] == 1 and p["simulazioni_prima"] == 1 and p["esito"] in ("passa", "non passa")
    assert "VERIFICA PROP" in p["output"] and [x["slug"] for x in p["opzioni"]["book"]] == [
        "drift_pullback", "gold_asian_range_pct1", "overnight_bias_orb"]
    assert p["opzioni"]["costi"]["report_rt"] > 0
    assert stati(lab)["vaultbreak_v8"] == ("pronta" if p["esito"] == "passa" else "non entra")
    with pytest.raises(Doppione, match="book v1"):
        ingressi.prova_ingresso(lab, "prop", "vaultbreak_v8", "mario")

    # il costo del micro giusto arriva al gate: Gold su MGC
    if "gold_asian_range" in stati(lab):
        g = ingressi.prova_ingresso(lab, "prop", "gold_asian_range", "mario")
        pe = impostazioni.ultima(lab, "prop_eval")["corpo"]["programmi"]["lucidflex_50k"]
        assert g["opzioni"]["costi"]["micro_rt"] == (pe.get("comm_rt") or {}).get("MGC", pe["comm_micro_rt"])

    # esclusa: niente prove finché non si riammette
    with pytest.raises(Rifiutata, match="nota"):
        ingressi.escludi(lab, "prop", "vaultbreak", True, " ", "mario")
    ingressi.escludi(lab, "prop", "vaultbreak_v8", True, "troppo simile a DPB", "mario")
    assert stati(lab)["vaultbreak_v8"] == "esclusa"
    with pytest.raises(Doppione):
        ingressi.escludi(lab, "prop", "vaultbreak_v8", True, "ancora", "mario")
    ingressi.escludi(lab, "prop", "vaultbreak_v8", False, "ci ripenso", "mario")
    assert stati(lab)["vaultbreak_v8"] in ("pronta", "non entra")         # l'ultima prova vince sulla storica

    # il blocco morbido: senza prova passata contro il book di partenza serve una deroga, che resta sulla voce
    b = impostazioni.ultima(lab, "book")
    nuovo = b["corpo"] | {"strategie": b["corpo"]["strategie"] + [{"slug": "vaultbreak", "micro": 1}]}
    with pytest.raises(impostazioni.SenzaProva, match="vaultbreak"):
        impostazioni.salva(lab, "book", nuovo, "prova", "mario", 1)
    nuovo["strategie"][-1]["deroga"] = "la voglio vedere dal vivo"
    v2 = impostazioni.salva(lab, "book", nuovo, "VaultBreak base con deroga", "mario", 1)
    assert v2["corpo"]["strategie"][-1]["deroga"] == "la voglio vedere dal vivo"
    assert "deroga" not in v2["corpo"]["strategie"][0]                      # le altre voci senza il campo
    vv = {v["slug"]: v for v in ingressi.versioni(lab, "prop")["versioni"]}
    assert vv["vaultbreak"]["stato"] == "attiva" and vv["vaultbreak"]["deroga"]
    assert vv["vaultbreak_v8"]["stato"] == "da riprovare"                   # la prova era contro il book v1
    # chi è già dentro non vuole né prova né deroga per restare (anche cambiando i micro)
    v3 = v2["corpo"] | {"strategie": [x | {"micro": 2} if x["slug"] == "drift_pullback" else x
                                      for x in v2["corpo"]["strategie"]]}
    assert impostazioni.salva(lab, "book", v3, "DPB a 2", "mario", 2)["versione"] == 3

    # il live: lo stesso schema, ma la prova non si fa finché verifica_live è una bozza
    assert ingressi.versioni(lab, "live")["prova_possibile"] is False
    assert set(stati(lab, "live").values()) <= {"da provare"}
    with pytest.raises(Rifiutata, match="live"):
        ingressi.prova_ingresso(lab, "live", "vaultbreak_v8", "mario")
    with pytest.raises(NonTrovata):
        ingressi.versioni(lab, "funded")


def test_api(lab, db_url, monkeypatch):
    for k, v in (("DATABASE_URL", db_url), ("LAB_TOKEN_MARIO", M), ("LAB_TOKEN_AGENTE", A), ("LAB_WORKER", "0")):
        monkeypatch.setenv(k, v)
    from lab.api import app
    hm, ha = {"Authorization": f"Bearer {M}"}, {"Authorization": f"Bearer {A}"}
    with TestClient(app) as c:
        assert c.get("/api/destinazioni/prop", headers=ha).status_code == 403
        d = c.get("/api/destinazioni/prop", headers=hm).json()
        assert d["book"] == {"versione": 1, "prop": "lucidflex_50k"} and "da riprovare" in d["stati"]
        assert c.get("/api/destinazioni/nessuna", headers=hm).status_code == 404
        r = c.post("/api/destinazioni/prop/vaultbreak_v8/esclusione", json={"esclusa": True, "nota": "no"}, headers=ha)
        assert r.status_code == 403
        r = c.post("/api/destinazioni/prop/vaultbreak_v8/esclusione", json={"esclusa": True, "nota": "no"}, headers=hm)
        assert r.status_code == 201 and r.json()["attiva"] is True
        r = c.post("/api/destinazioni/prop/vaultbreak_v8/prova", json={}, headers=hm)
        assert r.status_code == 422 and "esclusa" in r.json()["detail"]["dettagli"]
        b = c.get("/api/impostazioni/book", headers=hm).json()
        corpo = b["corpo"] | {"strategie": b["corpo"]["strategie"] + [{"slug": "vaultbreak", "micro": 1}]}
        r = c.post("/api/impostazioni/book", json={"corpo": corpo, "nota": "x", "base_versione": 1}, headers=hm)
        assert r.status_code == 422 and r.json()["detail"]["errore"] == "senza_prova"
        assert all(p["storico"] for p in c.get("/api/destinazioni/prop/prove", headers=hm).json()["prove"])



def test_i_costi_della_candidata_arrivano_al_gate(monkeypatch):
    """La candidata porta i suoi costi (report, micro) nella spec --cand, come le strategie del book."""
    import json
    import subprocess
    from pathlib import Path
    from types import SimpleNamespace

    from lab import giudice
    visto = {}

    def finto(cmd, **k):
        visto["argv"] = json.loads(Path(cmd[-1]).read_text())["argv"]
        raise subprocess.TimeoutExpired(cmd, 1)
    monkeypatch.setattr(subprocess, "run", finto)
    gm = SimpleNamespace(prop="p", delta_iid_min_pp=0, n_sim=1, seed=1)
    with pytest.raises(giudice.ErroreGiudizio, match="oltre"):
        giudice.giudica_book(("GAR_OOS.xlsx", b"x", 1.0, 25.0, 2.6), [("DPB.xlsx", b"x", 1.0, None, None)],
                             SimpleNamespace(gate_marginale=gm), {"programmi": {"p": {}}})
    argv = visto["argv"]
    assert argv[argv.index("--cand") + 1].endswith("cand_GAR_OOS.xlsx:1:25:2.6")
    assert argv[argv.index("--book") + 1].endswith("0_DPB.xlsx:1")


def test_soglia_oos_e_slippage_nella_prova(lab):
    """La prova d'ingresso prop: l'OOS sotto le soglie del perimetro non entra; lo slippage va nel costo del micro."""
    per = impostazioni.ultima(lab, "perimetro")
    dest = per["corpo"]["destinazioni"]
    severo = per["corpo"] | {"destinazioni": dest | {"prop": dest["prop"] | {"oos_errori_standard_min": 50}}}
    impostazioni.salva(lab, "perimetro", severo, "OOS severissimo", "mario", per["versione"])
    with pytest.raises(Rifiutata, match="l'OOS non supera le soglie del perimetro .* errori standard dell'OOS"):
        ingressi.prova_ingresso(lab, "prop", "vaultbreak_v8", "mario")
    assert ingressi.prove(lab, "prop", "vaultbreak_v8")[-1]["storico"]          # nessuna prova scritta

    v = impostazioni.ultima(lab, "perimetro")
    mite = severo | {"destinazioni": dest | {"prop": dest["prop"] | {"oos_errori_standard_min": 0.01}},
                     "costi": {"slippage_tick_per_lato": 1}}
    impostazioni.salva(lab, "perimetro", mite, "OOS mite, 1 tick", "mario", v["versione"])
    p = ingressi.prova_ingresso(lab, "prop", "vaultbreak_v8", "mario")
    c, so = p["opzioni"]["costi"], p["opzioni"]["soglia_oos"]
    assert c["slippage_tick_per_lato"] == 1 and c["perimetro_versione"] == v["versione"] + 1
    assert c["slippage_micro_rt"] == pytest.approx(1.0)                        # NQ: 2 x 0,25 x 20 / 10
    assert so["mancano"] == [] and so["oos"]["errori_standard"] > 0.01 and so["is"]["trade"] > 0
    # lo slippage del mercato della candidata (NQ), non quello di costi
    v = impostazioni.ultima(lab, "perimetro")
    mercati = mite["mercati"] | {"NQ": mite["mercati"]["NQ"] | {"slippage_tick_per_lato": 0}}
    impostazioni.salva(lab, "perimetro", mite | {"mercati": mercati}, "NQ senza slippage", "mario", v["versione"])
    b = impostazioni.ultima(lab, "book")
    nuovo = b["corpo"] | {"strategie": b["corpo"]["strategie"] + [{"slug": "vaultbreak", "micro": 1, "deroga": "x"}]}
    impostazioni.salva(lab, "book", nuovo, "un book nuovo per riprovare", "mario", b["versione"])
    p2 = ingressi.prova_ingresso(lab, "prop", "vaultbreak_v8", "mario")
    assert p2["opzioni"]["costi"]["slippage_tick_per_lato"] == 0 and p2["opzioni"]["costi"]["slippage_micro_rt"] == 0
