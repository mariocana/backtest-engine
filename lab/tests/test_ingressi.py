"""Le destinazioni: dal 17/12/2026 la prop non ha più prove d'ingresso, stati delle versioni, esclusioni né blocco
morbido (ogni prop ha il suo book, senza prove); restano per il live. Qui: la prop è inerte, il live come prima."""
import pytest
from fastapi.testclient import TestClient

from lab import archivio
from lab import ingressi, storico
from lab.semina import TRADING_LAB, semina
from lab.strategie import NonTrovata, Rifiutata

serve_archivio = pytest.mark.skipif(not archivio.disponibile(),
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


def stati(conn, dest="live"):
    return {v["slug"]: v["stato"] for v in ingressi.versioni(conn, dest)["versioni"]}


def test_la_prop_non_ha_piu_prove_stati_ed_esclusioni(conn):
    """Per la prop le funzioni che scrivono o calcolano gli stati rifiutano; le prove di prima si leggono ancora."""
    for f, a in ((ingressi.versioni, ()), (ingressi.prova_ingresso, ("vaultbreak_v8", "mario")),
                 (ingressi.escludi, ("vaultbreak_v8", True, "no", "mario"))):
        with pytest.raises(Rifiutata, match="non ci sono più prove"):
            f(conn, "prop", *a)
    assert ingressi.prove(conn, "prop") == []
    with pytest.raises(NonTrovata):
        ingressi.versioni(conn, "funded")


@serve_archivio
def test_il_live_come_prima_e_la_prop_senza_stati(lab):
    # la storia delle prove prop (gate marginale di lab.py) non si scrive più
    assert ingressi.prove(lab, "prop") == []
    # il live: lo stesso schema, ma la prova non si fa finché verifica_live è una bozza
    assert ingressi.versioni(lab, "live")["prova_possibile"] is False
    assert set(stati(lab, "live").values()) <= {"da provare"}
    with pytest.raises(Rifiutata, match="live"):
        ingressi.prova_ingresso(lab, "live", "vaultbreak_v8", "mario")


@serve_archivio
def test_api(lab, db_url, monkeypatch):
    for k, v in (("DATABASE_URL", db_url), ("LAB_TOKEN_MARIO", M), ("LAB_TOKEN_AGENTE", A), ("LAB_WORKER", "0")):
        monkeypatch.setenv(k, v)
    from lab.api import app
    hm, ha = {"Authorization": f"Bearer {M}"}, {"Authorization": f"Bearer {A}"}
    with TestClient(app) as c:
        assert c.get("/api/destinazioni/live", headers=ha).status_code == 403
        d = c.get("/api/destinazioni/live", headers=hm).json()
        assert d["book"] is None and "da riprovare" in d["stati"]
        assert c.get("/api/destinazioni/nessuna", headers=hm).status_code == 404
        # la prop: niente stati, prove ed esclusioni
        assert c.get("/api/destinazioni/prop", headers=hm).status_code == 422
        r = c.post("/api/destinazioni/prop/vaultbreak_v8/esclusione", json={"esclusa": True, "nota": "no"}, headers=hm)
        assert r.status_code == 422 and "non ci sono più prove" in r.json()["detail"]["dettagli"]
        assert c.post("/api/destinazioni/prop/vaultbreak_v8/prova", json={}, headers=hm).status_code == 422
        r = c.post("/api/destinazioni/live/vaultbreak_v8/esclusione", json={"esclusa": True, "nota": "no"}, headers=ha)
        assert r.status_code == 403
        # il book si cambia senza prove né deroga
        b = c.get("/api/impostazioni/book?chiave=lucidflex_50k", headers=hm).json()
        corpo = b["corpo"] | {"strategie": b["corpo"]["strategie"] + [{"slug": "vaultbreak", "micro": 1}]}
        r = c.post("/api/impostazioni/book", json={"corpo": corpo, "nota": "x", "base_versione": 1}, headers=hm)
        assert r.status_code == 201 and r.json()["versione"] == 2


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
