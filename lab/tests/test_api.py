import pytest
from fastapi.testclient import TestClient

from lab import catena, db
from lab.importa import leggi

MARIO = "m" * 40
AGENTE = "a" * 40
GIUDICE = "g" * 40


@pytest.fixture
def client(db_url, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setenv("LAB_TOKEN_MARIO", MARIO)
    monkeypatch.setenv("LAB_TOKEN_AGENTE", AGENTE)
    monkeypatch.setenv("LAB_TOKEN_GIUDICE", GIUDICE)
    monkeypatch.setenv("LAB_WORKER", "0")          # le run le esegue il test, in modo sincrono
    from lab.api import app
    with TestClient(app) as c:
        yield c


def h(t):
    return {"Authorization": f"Bearer {t}"}


def test_health_pubblico(client):
    r = client.get("/health")
    assert r.status_code == 200 and r.json()["ok"] and r.json()["migrazioni"] == ["001_eventi", "002_impostazioni", "003_strategie", "004_run", "005_verdetti", "006_book_oos_replica", "007_meccanica", "008_storico", "009_pipeline_generale", "010_simulazioni", "011_versioni_book", "012_ingressi", "013_conti", "014_sentinella", "015_sentinella_bridge", "016_sentinella_cursore", "017_modello", "018_dal_vivo", "019_griglia", "020_portafoglio_live", "021_paperlab", "022_modello_panchina", "023_book_per_prop", "024_misure_book", "025_qta_frazionaria", "026_ritardo", "027_cancelli"]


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
    assert r["ok"] and {s["catena"]: s["voci"] for s in r["catene"]} == {"registro": 10, "prova": 0, "storico": 0, "conti": 0, "paperlab": 0}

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
    with db.connetti(db_url) as c:
        semina(c)
    return client


def test_impostazioni_elenco_e_lettura(seminato):
    el = seminato.get("/api/impostazioni", headers=h(AGENTE)).json()["impostazioni"]
    assert {i["tipo"]: i["versione"] for i in el} == {t: 1 for t in
                                                      ("perimetro", "pipeline", "verifica_prop", "verifica_live",
                                                       "pipeline_prop", "pipeline_live", "prop_eval", "prop_funded", "commissioni_base")} | {
        "book": None, "portafoglio_live": None}         # book e portafoglio non si seminano: li decide Mario
    assert {i["tipo"] for i in el if i["superata_da"]} == {"pipeline_prop", "pipeline_live"}
    per = seminato.get("/api/impostazioni/perimetro", headers=h(AGENTE)).json()
    assert per["corpo"]["mercati"]["NQ"] == {"dati": True, "slippage_tick_per_lato": None} and "origine_testo" not in per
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
    corpo = seminato.get("/api/impostazioni/verifica_prop", headers=h(MARIO)).json()["corpo"]
    corpo["via_a"]["wr_min"] = 155
    r = seminato.post("/api/impostazioni/verifica_prop", json={"corpo": corpo, "nota": "x", "base_versione": 1},
                      headers=h(MARIO))
    assert r.status_code == 422 and r.json()["detail"]["errore"] == "schema"
    corpo["via_a"]["wr_min"] = 55
    corpo["gate_marginale"]["prop"] = "nessuna"
    r = seminato.post("/api/impostazioni/verifica_prop", json={"corpo": corpo, "nota": "x", "base_versione": 1},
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
    assert d_agente["uccisa"] is None and d_agente["passo"] == "is"
    assert d_agente["report"] is None and "dossier" not in d_agente["documenti"]
    assert all("sha256" not in ev and "report_id" not in ev for ev in d_agente["cronologia"])
    d_mario = c.get("/api/strategie/fine_mese", headers=M).json()
    assert len(d_mario["report"]) == 1 and "dossier" in d_mario["documenti"]

    assert c.post("/api/strategie/fine_mese/uccidi", json={"passo": "user", "motivo": "x"}, headers=A).status_code == 403
    assert c.post("/api/strategie/fine_mese/uccidi", json={"passo": "user", "motivo": "basta"},
                  headers=M).json()["uccisa"]["passo"] == "user"
    el_ = [s for s in c.get("/api/strategie", headers=A).json()["strategie"] if s["slug"] == "fine_mese"][0]
    assert el_["uccisa"]["da"] == "Lab"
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
    assert r.status_code == 422 and "manca la meccanica" in r.json()["detail"]["dettagli"]       # leggibile dal desk
    mec = c.post("/api/strategie/via_api/run", json={"tipo": "meccanica"}, headers=A)
    with db.connetti(db_url) as conn:
        assert run.esegui_prossima(conn)["metriche"]["troncamento"]["esito"] == "passa"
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
    assert [x["id"] for x in c.get("/api/strategie/via_api/run", headers=A).json()["run"]] == [mec.json()["id"], rid]
    assert c.get("/api/strategie/via_api", headers=A).json()["passo"] == "misurata"


# ---------------------------------------------------------------- ruoli (fase 5a)

CHI = {"mario": MARIO, "agente": AGENTE, "giudice": GIUDICE}
MATRICE = [  # metodo, percorso, corpo, ruoli che possono
    ("post", "/api/strategie", {"slug": "x2", "titolo": "t", "porta": "user", "orizzonte": "intraday", "mercato": "NQ"},
     {"mario", "agente"}),
    ("post", "/api/strategie/x/documenti/spec", {"testo": "t"}, {"mario", "agente"}),
    ("post", "/api/strategie/x/spec/1/blocca", None, {"mario", "agente"}),
    ("post", "/api/strategie/x/codice/easylanguage", {"testo": "t", "nome_file": "f", "spec_versione": 1}, {"mario", "agente"}),
    ("post", "/api/strategie/x/run", {"tipo": "misura"}, {"mario", "agente"}),
    ("post", "/api/strategie/x/run", {"tipo": "griglia"}, {"mario", "giudice"}),     # mai a chi scrive (fase 6)
    ("get", "/api/strategie/x/robustezza", None, {"mario", "giudice"}),
    ("post", "/api/strategie/x/uccidi", {"passo": "critic", "motivo": "m"}, {"mario", "agente"}),
    ("post", "/api/simulazioni", {"strategie": []}, {"mario", "giudice"}),
    ("get", "/api/simulazioni", None, {"mario", "giudice"}),
    ("get", "/api/export", None, {"mario"}),
    ("post", "/api/export", None, {"mario"}),
    ("get", "/api/export.zip", None, {"mario"}),
    ("post", "/api/strategie/x/report?fase=is&spec_versione=1&nome_file=r.xlsx", b"x", {"mario"}),
    ("post", "/api/impostazioni/perimetro", {"corpo": {}, "nota": "n", "base_versione": 1}, {"mario"}),
    ("get", "/api/report/1", None, {"mario", "giudice"}),
    ("get", "/api/report/1/xlsx", None, {"mario", "giudice"}),
    ("post", "/api/strategie/x/giudizi", {"fase": "s1", "report_id": 1}, {"mario", "giudice"}),
    ("post", "/api/giudizi/1/verbale", {}, {"mario", "giudice"}),
    ("post", "/api/giudizi/1/replica", {"report_mc_id": 1}, {"mario", "giudice"}),
    ("get", "/api/strategie/x/documenti/dossier", None, {"mario", "giudice"}),
    ("get", "/api/conti/x/trade", None, {"mario"}),                       # i trade reali (fase 2): solo Mario
    ("get", "/api/paperlab", None, {"mario"}),                            # il Paperlab (fase 8): solo Mario
    ("get", "/api/paperlab/x", None, {"mario"}),
    ("post", "/api/paperlab/evolvi", None, {"mario"}),
    ("post", "/api/paperlab/x/segno", {"tipo": "pin"}, {"mario"}),
    ("post", "/api/paperlab/x/proponi", {}, {"mario"}),
    ("post", "/api/paperlab/proposte/1/collega", {"slug": "x"}, {"mario"}),
    ("get", "/api/eventi?catena=paperlab", None, {"mario"}),
]


@pytest.mark.parametrize("metodo, percorso, corpo, possono", MATRICE)
def test_matrice_ruoli(seminato, metodo, percorso, corpo, possono):
    for ruolo, tok in CHI.items():
        kw = {"content": corpo} if isinstance(corpo, bytes) else ({"json": corpo} if corpo is not None else {})
        r = getattr(seminato, metodo)(percorso, headers=h(tok), **kw)
        assert (r.status_code == 403) == (ruolo not in possono), (ruolo, r.status_code, r.text[:200])


def test_il_giudice_vede_i_numeri_l_agente_no(seminato):
    from lab.tests.test_strategie import DUE, ORA, xlsx
    c = seminato
    c.post("/api/strategie", json={"slug": "g1", "titolo": "t", "porta": "user", "orizzonte": "intraday",
                                   "mercato": "NQ"}, headers=h(AGENTE))
    c.post("/api/strategie/g1/documenti/spec", json={"testo": "via: B"}, headers=h(AGENTE))
    c.post("/api/strategie/g1/documenti/dossier", json={"testo": "t 2,1"}, headers=h(MARIO))
    c.post("/api/strategie/g1/spec/1/blocca", headers=h(AGENTE))
    tre = DUE + [(DUE[0][0].replace(day=18), 18200.0, DUE[0][2].replace(day=18), 18260.0, 1200.0)]
    rid = c.post("/api/strategie/g1/report?fase=s1&spec_versione=1&nome_file=s1.xlsx", content=xlsx(tre, export=ORA),
                 headers=h(MARIO)).json()["id"]
    g = c.post("/api/strategie/g1/giudizi", json={"fase": "s1", "report_id": rid}, headers=h(GIUDICE))
    assert g.status_code == 201, g.text
    gid = g.json()["id"]
    assert "Commissione: ASSENTE" in g.json()["output"]                  # il report sintetico non ha commissione
    assert c.post(f"/api/giudizi/{gid}/verbale", json={}, headers=h(GIUDICE)).status_code == 422   # preliminare NO
    v = c.post(f"/api/giudizi/{gid}/verbale", json={"esito": "invalido", "nota": "senza commissione"}, headers=h(GIUDICE))
    assert v.status_code == 201 and v.json()["verdetti"][0]["esito"] == "invalido"
    agente = c.get(f"/api/giudizi/{gid}", headers=h(AGENTE)).json()
    assert set(agente) == {"id", "slug", "fase", "spec_versione", "creato_il", "verdetti"}
    assert agente["verdetti"] == [{"fase": "s1", "esito": "invalido", "creato_il": agente["verdetti"][0]["creato_il"]}]
    assert "output" in c.get(f"/api/giudizi/{gid}", headers=h(GIUDICE)).json()
    dg = c.get("/api/strategie/g1", headers=h(GIUDICE)).json()
    assert dg["report"] and "dossier" in dg["documenti"]
    assert c.get("/api/strategie/g1", headers=h(AGENTE)).json()["report"] is None
    ev = c.get("/api/strategie/g1", headers=h(AGENTE)).json()["cronologia"]
    assert all("esito_script" not in e and "report_id" not in e for e in ev)
    assert any(e["kind"] == "verdetto" and e["esito"] == "invalido" for e in ev)
