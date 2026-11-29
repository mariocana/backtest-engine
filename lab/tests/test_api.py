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
    from lab.api import app
    with TestClient(app) as c:
        yield c


def h(t):
    return {"Authorization": f"Bearer {t}"}


def test_health_pubblico(client):
    r = client.get("/health")
    assert r.status_code == 200 and r.json()["ok"] and r.json()["migrazioni"] == ["001_eventi"]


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
