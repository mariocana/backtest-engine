"""Strategie e versioni (01/12/2026): una riga del Lab è una versione, la strategia è la radice della famiglia;
gli input vengono dai report, nome sessione e fuso dalla scheda; il book è un'impostazione versionata."""
import pytest
from fastapi.testclient import TestClient

from lab import archivio
from lab import impostazioni, storico
from lab import strategie as st
from lab.semina import TRADING_LAB, semina

pytestmark = pytest.mark.skipif(not archivio.disponibile(),
                                reason="servono i report di multicharts/strategies (sul disco o nel Lab)")
M, A = "m" * 32, "a" * 32
SLUG = ("vaultbreak", "vaultbreak_v8", "gold_asian_range", "gold_asian_range_pct1", "drift_pullback",
        "overnight_bias_orb")


@pytest.fixture
def lab(conn):
    semina(conn, TRADING_LAB)
    storico.importa(conn, storico.piano([v for v in storico.MANIFESTO if v.slug in SLUG]))
    assert storico.versioni_e_book(conn)[-1] == "book v1"
    assert storico.versioni_e_book(conn) == []                       # si può rilanciare
    return conn


def test_vaultbreak_due_versioni_dello_stesso_codice(lab):
    v8 = st.versione_di(lab, "vaultbreak_v8")
    assert (v8["strategia"], v8["strategia_titolo"], v8["nome"]) == ("vaultbreak", "VaultBreak", "v8")
    assert v8["input"]["NoiseMult"] == "0.3" and v8["input"]["CarryGuard"] == "1" and "Commission" not in v8["input"]
    assert v8["grafico"] == {"simbolo": "@NQ", "timeframe": "30 Minutes", "sessione": "Globex", "fuso": "Exchange (CT)"}
    assert v8["input_da"] == "VB8_S5_OOS_2025-2026.xlsx"
    base = st.versione_di(lab, "vaultbreak")
    assert base["nome"] == "base" and base["input"]["NoiseMult"] == "0.60" and base["grafico"]["timeframe"] == "5 Minutes"


def test_gold_pct1_versione_del_book(lab):
    s = next(x for x in st.elenco(lab) if x["slug"] == "gold_asian_range_pct1")
    assert s["madre"] == "gold_asian_range" and s["uccisa"] is None and s["verdetti"] == {}   # il book è una prova
    assert s["versione"]["strategia"] == "gold_asian_range" and s["versione"]["nome"] == "pct1"
    rep = {r["nome_file"]: r["fase"] for r in st.indice(lab, "gold_asian_range_pct1")["report"]}
    assert rep == {"GAR_S4_IS_A_pct1.xlsx": "is", "GAR_S5_OOS_A_pct1_2025-2026.xlsx": "oos"}
    assert "OOS visto" in st.importata(st.eventi(lab, "gold_asian_range_pct1"))["nota"]
    a = {r["nome_file"] for r in st.indice(lab, "gold_asian_range")["report"]}     # la A non ha più i file di pct1
    assert "GAR_S5_OOS_A_2025-2026.xlsx" in a and not any("pct1" in x for x in a)
    assert st.versione_di(lab, "gold_asian_range")["nome"] == "A"


def test_la_scheda_si_aggiunge(lab):
    with pytest.raises(st.Doppione):
        st.scrivi_scheda(lab, "vaultbreak_v8", "v8", "Globex", "Exchange (CT)", "dalla SPEC (lab.storico)", "mario")
    v = st.scrivi_scheda(lab, "vaultbreak_v8", "v8 corso", "Globex", "Exchange (CT)", None, "mario")
    assert v["nome"] == "v8 corso" and v["scheda"]["n"] == 2
    with pytest.raises(st.NonTrovata):
        st.scrivi_scheda(lab, "nessuna", "x", None, None, None, "mario")


def test_il_book(lab):
    b = impostazioni.ultima(lab, "book", "lucidflex_50k")
    assert b["versione"] == 1 and b["corpo"]["prop"] == "lucidflex_50k"
    assert [(x["slug"], x["micro"]) for x in b["corpo"]["strategie"]] == [
        ("drift_pullback", 1), ("gold_asian_range_pct1", 1), ("overnight_bias_orb", 1)]
    corpo = b["corpo"] | {"strategie": b["corpo"]["strategie"] + [{"slug": "nessuna", "micro": 1}]}
    with pytest.raises(impostazioni.RiferimentoMancante, match="nessuna"):
        impostazioni.salva(lab, "book", corpo, "prova", "mario", 1)
    corpo = b["corpo"] | {"strategie": b["corpo"]["strategie"] + [{"slug": "drift_pullback", "micro": 2}]}
    with pytest.raises(impostazioni.Invalida, match="una volta"):
        impostazioni.salva(lab, "book", corpo, "prova", "mario", 1)
    # senza blocco morbido (17/12/2026): una versione nuova entra senza prova d'ingresso né deroga
    corpo = b["corpo"] | {"strategie": b["corpo"]["strategie"] + [{"slug": "vaultbreak_v8", "micro": 1}]}
    assert impostazioni.salva(lab, "book", corpo, "VaultBreak v8 dentro", "mario", 1)["versione"] == 2
    with pytest.raises(impostazioni.Invalida, match="deroga"):                  # il campo non c'è più
        impostazioni.normalizza("book", corpo | {"strategie": [x | {"deroga": "x"} for x in corpo["strategie"]]})


def test_api(lab, db_url, monkeypatch):
    for k, v in (("DATABASE_URL", db_url), ("LAB_TOKEN_MARIO", M), ("LAB_TOKEN_AGENTE", A), ("LAB_WORKER", "0")):
        monkeypatch.setenv(k, v)
    from lab.api import app
    with TestClient(app) as c:
        d = c.get("/api/strategie/vaultbreak_v8", headers={"Authorization": f"Bearer {M}"}).json()
        assert [x["nome"] for x in d["versione"]["versioni"]] == ["base", "v8"]
        r = c.put("/api/strategie/vaultbreak_v8/versione", json={"nome": "v8", "sessione": "Globex 30 min"},
                  headers={"Authorization": f"Bearer {A}"})
        assert r.status_code == 403
        r = c.put("/api/strategie/vaultbreak_v8/versione", json={"nome": "v8", "sessione": "Globex 30 min"},
                  headers={"Authorization": f"Bearer {M}"})
        assert r.status_code == 200 and r.json()["grafico"]["sessione"] == "Globex 30 min" and r.json()["grafico"]["fuso"] is None
        el = c.get("/api/strategie", headers={"Authorization": f"Bearer {M}"}).json()["strategie"]
        assert {x["slug"]: x["versione"]["strategia"] for x in el}["gold_asian_range_pct1"] == "gold_asian_range"
        assert c.get("/api/impostazioni/book?chiave=lucidflex_50k", headers={"Authorization": f"Bearer {M}"}).json()["versione"] == 1
