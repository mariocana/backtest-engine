import pytest
from fastapi.testclient import TestClient

from lab import catena, db
from lab.importa import leggi

MARIO = "m" * 40
AGENTE = "a" * 40


@pytest.fixture
def client(db_url, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setenv("LAB_TOKEN_MARIO", MARIO)
    monkeypatch.setenv("LAB_TOKEN_AGENTE", AGENTE)
    monkeypatch.setenv("LAB_WORKER", "0")          # le run le esegue il test, in modo sincrono
    from lab.api import app
    with TestClient(app) as c:
        yield c


def h(t):
    return {"Authorization": f"Bearer {t}"}


def test_health_pubblico(client):
    r = client.get("/health")
    assert r.status_code == 200 and r.json()["ok"] and r.json()["migrazioni"] == ["001_eventi", "002_impostazioni", "003_strategie", "004_run"]


@pytest.mark.parametrize("headers", [{}, h("sbagliato" * 5), {"Authorization": MARIO}])
def test_senza_token_valido_401(client, headers):
    assert client.get("/api/verifica", headers=headers).status_code == 401


def test_ruoli(client):
    assert client.get("/api/io", headers=h(MARIO)).json() == {"ruolo": "mario"}
    assert client.get("/api/io", headers=h(AGENTE)).json() == {"ruolo": "agente"}


def test_verifica_e_eventi(client, db_url, registro_file):
    with db.connetti(db_url) as c:
        catena.importa(c, "registro", leggi(registro_file))
    r = client.get("/api/verifica", headers=h(MARIO)).json()
    assert r["ok"] and {s["catena"]: s["voci"] for s in r["catene"]} == {"registro": 10, "prova": 0}

    tutti = client.get("/api/eventi", headers=h(MARIO)).json()["eventi"]
    assert len(tutti) == 10 and tutti[4]["kind"] == "measure" and "metrics" in tutti[4]
    assert all(e["importato"] for e in tutti)

    ml = client.get("/api/eventi", params={"idea": "monday_long"}, headers=h(MARIO)).json()["eventi"]
    assert [e["kind"] for e in ml] == ["idea", "measure", "killed"]
    dopo = client.get("/api/eventi", params={"dopo": 7}, headers=h(MARIO)).json()["eventi"]
    assert [e["seq"] for e in dopo] == [8, 9]


def test_agente_non_vede_numeri(client, db_url, registro_file):
    with db.connetti(db_url) as c:
        catena.importa(c, "registro", leggi(registro_file))
    ev = client.get("/api/eventi", headers=h(AGENTE)).json()["eventi"]
    assert len(ev) == 10
    for e in ev:
        assert not {"metrics", "reason", "text", "spec", "data_versions", "hash", "prev"} & e.keys(), e
    misura = next(e for e in ev if e["kind"] == "measure")
    assert misura == {"seq": 4, "ts": misura["ts"], "kind": "measure", "idea": "monday_long",
                      "catena": "registro", "importato": True}


def test_catena_sconosciuta_422(client):
    assert client.get("/api/eventi", params={"catena": "altro"}, headers=h(MARIO)).status_code == 422


def test_token_corto_rifiutato(monkeypatch):
    from lab import auth
    monkeypatch.setenv("LAB_TOKEN_MARIO", "corto")
    with pytest.raises(RuntimeError, match="almeno 32"):
        auth.tokens()


def test_token_uguali_rifiutati(monkeypatch):
    from lab import auth
    monkeypatch.setenv("LAB_TOKEN_MARIO", MARIO)
    monkeypatch.setenv("LAB_TOKEN_AGENTE", MARIO)
    with pytest.raises(RuntimeError, match="diversi"):
        auth.tokens()


# ---------------------------------------------------------------- impostazioni (fase 2)

@pytest.fixture
def seminato(client, db_url):
    from lab.semina import TRADING_LAB, semina
    if not (TRADING_LAB / "multicharts" / "docs" / "prop_firms.ini").exists():
        pytest.skip("servono research-engine e multicharts accanto a backtest-engine")
    with db.connetti(db_url) as c:
        semina(c)
    return client


def test_impostazioni_elenco_e_lettura(seminato):
    el = seminato.get("/api/impostazioni", headers=h(AGENTE)).json()["impostazioni"]
    assert {i["tipo"]: i["versione"] for i in el} == {t: 1 for t in
                                                      ("perimetro", "pipeline_prop", "pipeline_live", "prop_eval", "prop_funded")}
    per = seminato.get("/api/impostazioni/perimetro", headers=h(AGENTE)).json()
    assert per["corpo"]["mercati"]["NQ"] == {"dati": True} and "origine_testo" not in per
    con = seminato.get("/api/impostazioni/perimetro", params={"testo": 1}, headers=h(MARIO)).json()
    assert con["origine_testo"].startswith("# Il perimetro")
    assert seminato.get("/api/impostazioni/inventato", headers=h(MARIO)).status_code == 404
    assert seminato.get("/api/impostazioni/perimetro", params={"versione": 7}, headers=h(MARIO)).status_code == 404


def test_impostazioni_scrittura_solo_mario(seminato):
    corpo = seminato.get("/api/impostazioni/perimetro", headers=h(MARIO)).json()["corpo"]
    corpo["misura"]["idee_al_mese_max"] = 10
    body = {"corpo": corpo, "nota": "più idee al mese", "base_versione": 1}
    assert seminato.post("/api/impostazioni/perimetro", json=body, headers=h(AGENTE)).status_code == 403
    r = seminato.post("/api/impostazioni/perimetro", json=body, headers=h(MARIO))
    assert r.status_code == 201 and r.json()["versione"] == 2 and r.json()["autore"] == "mario"
    # la stessa richiesta ora è su una base vecchia
    r = seminato.post("/api/impostazioni/perimetro", json=body, headers=h(MARIO))
    assert r.status_code == 409 and r.json()["detail"]["errore"] == "Conflitto"
    d = seminato.get("/api/impostazioni/perimetro/diff", headers=h(MARIO)).json()
    assert d["da"] == 1 and d["a"] == 2 and d["cambi"] == [
        {"percorso": "misura.idee_al_mese_max", "prima": 8, "dopo": 10}]
    vv = seminato.get("/api/impostazioni/perimetro/versioni", headers=h(MARIO)).json()["versioni"]
    assert [v["versione"] for v in vv] == [1, 2] and "corpo" not in vv[0]
    assert seminato.get("/api/verifica", headers=h(MARIO)).json()["ok"]


def test_impostazioni_schema_e_riferimenti_422(seminato):
    corpo = seminato.get("/api/impostazioni/pipeline_prop", headers=h(MARIO)).json()["corpo"]
    corpo["gate_is"]["wr_min"] = 155
    r = seminato.post("/api/impostazioni/pipeline_prop", json={"corpo": corpo, "nota": "x", "base_versione": 1},
                      headers=h(MARIO))
    assert r.status_code == 422 and r.json()["detail"]["errore"] == "schema"
    corpo["gate_is"]["wr_min"] = 55
    corpo["gate_marginale"]["prop"] = "nessuna"
    r = seminato.post("/api/impostazioni/pipeline_prop", json={"corpo": corpo, "nota": "x", "base_versione": 1},
                      headers=h(MARIO))
    assert r.status_code == 422 and r.json()["detail"]["errore"] == "riferimento"


# ---------------------------------------------------------------- strategie (fase 3)

def test_strategie_flusso_completo_e_permessi(seminato):
    from lab.tests.test_strategie import DUE, ORA, xlsx
    c, M, A = seminato, h(MARIO), h(AGENTE)
    nuova = {"slug": "fine_mese", "titolo": "Flussi di fine mese", "porta": "researcher",
             "orizzonte": "intraday", "mercato": "NQ"}
    assert c.post("/api/strategie", json=nuova, headers=A).status_code == 201
    assert c.post("/api/strategie", json=nuova, headers=A).status_code == 409
    fuori = c.post("/api/strategie", json=nuova | {"slug": "oro", "mercato": "GC"}, headers=A)
    assert fuori.status_code == 422 and "mancano i dati" in fuori.json()["detail"]["dettagli"]

    assert c.post("/api/strategie/fine_mese/documenti/spec", json={"testo": "regole"}, headers=A).status_code == 201
    assert c.post("/api/strategie/fine_mese/documenti/dossier", json={"testo": "t 2,1"}, headers=M).status_code == 201
    assert c.get("/api/strategie/fine_mese/documenti/dossier", headers=A).status_code == 403
    assert c.get("/api/strategie/fine_mese/documenti/dossier", headers=M).json()["testo"] == "t 2,1"
    assert c.post("/api/strategie/fine_mese/spec/1/blocca", headers=A).status_code == 201

    el = "Inputs: StopPts(90);\n"
    k = c.post("/api/strategie/fine_mese/codice/easylanguage",
               json={"testo": el, "nome_file": "FineMese.txt", "spec_versione": 1}, headers=A)
    assert k.status_code == 201
    e = c.get("/api/strategie/fine_mese/codice/easylanguage/esporta", headers=A)
    assert e.text == el and 'filename="FineMese.txt"' in e.headers["content-disposition"]
    assert e.headers["x-lab-sha256"] == k.json()["sha256"]

    url = "/api/strategie/fine_mese/report?fase=is&spec_versione=1&nome_file=FM_IS.xlsx"
    dati = xlsx(DUE, export=ORA)
    assert c.post(url, content=dati, headers=A).status_code == 403
    rr = c.post(url, content=dati, headers=M | {"Content-Type": "application/octet-stream"})
    assert rr.status_code == 201 and rr.json()["n_trade"] == 2
    rid = rr.json()["id"]
    assert c.get(f"/api/report/{rid}", headers=A).status_code == 403
    assert len(c.get(f"/api/report/{rid}", headers=M).json()["trade"]) == 2
    assert c.get(f"/api/report/{rid}/xlsx", headers=M).content == dati

    d_agente = c.get("/api/strategie/fine_mese", headers=A).json()
    assert d_agente["stato"] == "TESTING" and d_agente["passo"] == "is"
    assert d_agente["report"] is None and "dossier" not in d_agente["documenti"]
    assert all("sha256" not in ev and "report_id" not in ev for ev in d_agente["cronologia"])
    d_mario = c.get("/api/strategie/fine_mese", headers=M).json()
    assert len(d_mario["report"]) == 1 and "dossier" in d_mario["documenti"]

    assert c.post("/api/strategie/fine_mese/uccidi", json={"passo": "user", "motivo": "x"}, headers=A).status_code == 403
    assert c.post("/api/strategie/fine_mese/uccidi", json={"passo": "user", "motivo": "basta"},
                  headers=M).json()["stato"] == "DEBUNKED"
    el_ = [s for s in c.get("/api/strategie", headers=A).json()["strategie"] if s["slug"] == "fine_mese"][0]
    assert el_["stato"] == "DEBUNKED"
    assert c.get("/api/strategie/inesistente", headers=M).status_code == 404
    assert c.get("/api/verifica", headers=M).json()["ok"]


# ---------------------------------------------------------------- run (fase 4)

def test_run_via_api(seminato, db_url, tmp_path, monkeypatch):
    from lab import run
    from lab.tests.test_run import MOTORE, STRATEGIA, scrivi_csv
    monkeypatch.setenv("LAB_DATI", str(tmp_path / "dati"))
    monkeypatch.delenv("DATALAKE_URL", raising=False)
    scrivi_csv(tmp_path / "dati" / "multicharts" / "NQ_1min.csv")
    c, M, A = seminato, h(MARIO), h(AGENTE)
    c.post("/api/strategie", json={"slug": "via_api", "titolo": "t", "porta": "user", "orizzonte": "intraday",
                                   "mercato": "NQ"}, headers=A)
    c.post("/api/strategie/via_api/documenti/ipotesi", json={"testo": "regola"}, headers=A)
    k = c.post("/api/strategie/via_api/codice/python", json={"testo": STRATEGIA, "nome_file": "p.py",
                                                             "ipotesi_versione": 1, "motore": MOTORE}, headers=A)
    assert k.status_code == 201 and k.json()["doc_tipo"] == "ipotesi"
    r = c.post("/api/strategie/via_api/run", json={"tipo": "misura"}, headers=A)
    assert r.status_code == 201 and r.json()["stato"] == "in coda"
    assert c.post("/api/strategie/via_api/run", json={"tipo": "is"}, headers=A).status_code == 403
    assert c.post("/api/strategie/via_api/run", json={"tipo": "s1"}, headers=A).status_code == 422   # niente SPEC
    with db.connetti(db_url) as conn:
        assert run.esegui_prossima(conn)["stato"] == "fatta"
    rid = r.json()["id"]
    agente = c.get(f"/api/run/{rid}", headers=A).json()
    assert agente["stato"] == "fatta" and agente["metriche"] == {"trade": 22} and agente["dati"] is None
    mario = c.get(f"/api/run/{rid}", headers=M).json()
    assert "errori_standard" in mario["metriche"] and mario["dati"][0]["nome"] == "NQ_1min.csv"
    assert [x["id"] for x in c.get("/api/strategie/via_api/run", headers=A).json()["run"]] == [rid]
    assert c.get("/api/strategie/via_api", headers=A).json()["passo"] == "misurata"
