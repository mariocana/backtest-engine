"""L'export del database (lab/esporta_db.py). pg_dump e pg_restore qui sono finti (LAB_PG_CLIENT): si prova il
contorno (il file solo se si legge, niente a metà, la password fuori dalla riga di comando, uno alla volta, chi può
farlo). Che il dump vero si ripristini si prova sul container: lab/README.md, "L'export del database"."""
import pytest

from lab import esporta_db
from lab.tests.test_api import AGENTE, MARIO, h
from lab.tests.test_api import client  # noqa: F401  (la fixture del client)

DSN = "postgresql://lab:segreta@pg.interno:5433/labdb"

PG_DUMP = """#!/bin/sh
echo "$@" > "$LOG_DIR/argv"
env > "$LOG_DIR/env"
while [ "$#" -gt 0 ]; do [ "$1" = "--file" ] && f="$2"; shift; done
printf 'PGDMP finto' > "$f"
{esci}
"""
PG_RESTORE = """#!/bin/sh
{righe}
"""
DUE_TABELLE = ('echo "1; 0 0 TABLE public evento lab"\n'
               'echo "2; 0 0 TABLE DATA public evento lab"\n'
               'echo "3; 0 0 TABLE DATA public conto lab"')


@pytest.fixture
def finti(tmp_path, monkeypatch):
    """Una cartella con pg_dump e pg_restore finti; si cambiano con scrivi(dump_esce=..., restore_righe=...)."""
    bin_, log = tmp_path / "bin", tmp_path / "log"
    bin_.mkdir()
    log.mkdir()

    def scrivi(dump_esce="exit 0", restore_righe=DUE_TABELLE):
        # LOG_DIR non passa nell'ambiente di pg_dump (è pulito): lo scriviamo dentro lo script
        for nome, testo in (("pg_dump", PG_DUMP.replace("$LOG_DIR", str(log)).format(esci=dump_esce)),
                            ("pg_restore", PG_RESTORE.format(righe=restore_righe))):
            (bin_ / nome).write_text(testo)
            (bin_ / nome).chmod(0o755)
    scrivi()
    monkeypatch.setenv("LAB_PG_CLIENT", str(bin_))
    monkeypatch.setenv("LAB_TOKEN_MARIO", MARIO)
    out = tmp_path / "out"
    out.mkdir()
    return {"scrivi": scrivi, "log": log, "out": out}


def test_export_nella_cartella(finti):
    r = esporta_db.scrivi(finti["out"], DSN)
    assert r["tabelle"] == 2 and r["byte"] == len("PGDMP finto")
    assert r["nome"].startswith("lab_") and r["nome"].endswith("Z.dump")
    assert [p.name for p in finti["out"].iterdir()] == [r["nome"]]                  # niente .tmp
    argv, env = (finti["log"] / "argv").read_text(), (finti["log"] / "env").read_text()
    assert "segreta" not in argv and "--format=custom" in argv                       # la password non è sulla riga
    assert "PGPASSWORD=segreta" in env and "PGHOST=pg.interno" in env and "PGPORT=5433" in env
    assert "PGDATABASE=labdb" in env and MARIO not in env                            # niente token del Lab
    assert esporta_db.elenco(finti["out"])[0]["nome"] == r["nome"]


def test_un_dump_fallito_non_lascia_niente(finti):
    finti["scrivi"](dump_esce='echo "server version mismatch" >&2; exit 1')
    with pytest.raises(esporta_db.ErroreExport, match="server version mismatch"):
        esporta_db.scrivi(finti["out"], DSN)
    assert list(finti["out"].iterdir()) == []


def test_un_dump_senza_dati_non_si_tiene(finti):
    finti["scrivi"](restore_righe='echo "1; 0 0 TABLE public evento lab"')
    with pytest.raises(esporta_db.ErroreExport, match="non contiene dati"):
        esporta_db.scrivi(finti["out"], DSN)
    assert list(finti["out"].iterdir()) == []


def test_uno_alla_volta(finti):
    with esporta_db._lucchetto:
        with pytest.raises(esporta_db.Occupato):
            esporta_db.scrivi(finti["out"], DSN)


def test_senza_client_lo_dice(finti, monkeypatch, tmp_path):
    monkeypatch.setenv("LAB_PG_CLIENT", str(tmp_path / "vuota"))
    with pytest.raises(esporta_db.ErroreExport, match="pg_dump non c'è"):
        esporta_db.scrivi(finti["out"], DSN)


def test_api(client, finti, monkeypatch):  # noqa: F811
    assert client.get("/api/db/export", headers=h(AGENTE)).status_code == 403
    assert client.post("/api/db/export", headers=h(AGENTE)).status_code == 403
    # senza cartella: si scarica, e la cartella temporanea sparisce
    r = client.get("/api/db/export", headers=h(MARIO)).json()
    assert r == {"cartella": None, "montata": False, "export": []}
    assert client.post("/api/db/export", headers=h(MARIO)).status_code == 409
    r = client.get("/api/db/export.dump", headers=h(MARIO))
    assert r.status_code == 200 and r.content == b"PGDMP finto"
    assert "attachment" in r.headers["content-disposition"] and ".dump" in r.headers["content-disposition"]
    # con la cartella montata
    monkeypatch.setenv("LAB_BACKUP_DIR", str(finti["out"]))
    r = client.post("/api/db/export", headers=h(MARIO))
    assert r.status_code == 200, r.text
    nome = r.json()["nome"]
    st = client.get("/api/db/export", headers=h(MARIO)).json()
    assert st["montata"] and [x["nome"] for x in st["export"]] == [nome]
    assert client.get(f"/api/db/export/{nome}", headers=h(MARIO)).content == b"PGDMP finto"
    assert client.get(f"/api/db/export/{nome}", headers=h(AGENTE)).status_code == 403
    assert client.get("/api/db/export/..%2Fbin%2Fpg_dump", headers=h(MARIO)).status_code == 404
    assert client.get("/api/db/export/altro.dump", headers=h(MARIO)).status_code == 404
