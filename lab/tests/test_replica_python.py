"""La replica registrata sul python che c'è già (lab/python_storico.registra_replica) e il ritorno a una versione di
prima (torna_a). Lo storico è fatto a mano e il motore è finto: conta che cosa si scrive e che cosa no."""
import datetime as dt
import json

import pytest

from lab import catena, db, modello, python_storico as ps, run, strategie as st
from lab.tests.test_api import AGENTE, GIUDICE, MARIO, client, h  # noqa: F401  (fixture)
from lab.tests.test_run import MOTORE, STRATEGIA

SLUG = "vecchia"
TRADE = [(dt.datetime(2024, 1, g, 9, 30), dt.datetime(2024, 1, g, 14, 0)) for g in range(2, 12)]


def _storico(conn):
    v = catena.aggiungi(conn, "storico", "idea", {"idea": SLUG, "title": "Vecchia"})
    conn.execute("INSERT INTO strategia (slug, catena, titolo, porta, orizzonte, mercato, destinazione, nata_il, "
                 "evento_seq) VALUES (%s,'storico','Vecchia','user','intraday','NQ','prop',now(),%s)", (SLUG, v["seq"]))
    conn.execute("INSERT INTO documento (slug, tipo, versione, testo, sha256, autore) VALUES (%s,'spec',1,'x',%s,'storico')",
                 (SLUG, st.sha("x")))
    nomi = {"is": "IS.xlsx", "oos": "OOS.xlsx"}
    catena.aggiungi(conn, "storico", "importata", {"idea": SLUG, "nome": "Vecchia", "stato": "VALID", "stadi": {},
                                                   "verdetti": {"is": "passa"}, "rappresentativi": nomi, "origine": {}})
    for fase, nome in nomi.items():
        (rid,) = conn.execute(
            "INSERT INTO report (slug, fase, fonte, spec_versione, pipeline_versione, nome_file, xlsx, sha256, export_time, "
            "settings, n_trade, netto, autore, importato, pipeline_tipo) VALUES (%s,%s,'mc',1,1,%s,''::bytea,%s,now(),"
            "'{}',%s,100,'storico',true,'pipeline') RETURNING id", (SLUG, fase, nome, st.sha(nome), len(TRADE))).fetchone()
        for n, (a, b) in enumerate(TRADE):
            conn.execute("INSERT INTO trade (report_id, n, lato, qta, t_in, p_in, t_out, p_out, profitto) "
                         "VALUES (%s,%s,1,1,%s,100,%s,110,200)", (rid, n, a, b))
    k = ps._nuova_versione(conn, SLUG, STRATEGIA, "prova.py", MOTORE, [], "test")
    assert k["versione"] == 1


def _motore(monkeypatch, punti: float = 10, errore: str | None = None, intanto=None):
    def in_processo(req, simbolo, prefisso, **_):
        if intanto:
            intanto()
        if errore:
            return {"ok": False, "errore": errore}, None, []
        return {"ok": True, "parametri": {"EntryTime": 930}, "trade": [
            {"t_in": a.isoformat(), "lato": 1, "qta": 1, "p_in": 100, "t_out": b.isoformat(), "p_out": 100 + punti,
             "nome_out": "X"} for a, b in TRADE]}, [{"nome": "NQ_1min.csv", "sha256": "abc"}], []
    monkeypatch.setattr(run, "in_processo", in_processo)


def _righe(conn):
    return [conn.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
            for t in ("codice", "modello", "giudizio", "verdetto", "replica", "report")]


def _stato(conn):
    s = st.stato(conn, SLUG)
    return s["passo"], s["ferma"], s["repliche"], s["verdetti"]


@pytest.mark.parametrize("punti, esito, segno", [(10, "ok", "ok"), (5, "non ok", "non superata")])
def test_la_replica_si_registra_sul_python_che_c_e(conn, monkeypatch, punti, esito, segno):
    _storico(conn)
    assert modello.stato_replica(modello.replica(conn, SLUG, 1)) == "non registrata"
    righe, stato = _righe(conn), _stato(conn)
    _motore(monkeypatch, punti)
    r = ps.registra_replica(conn, SLUG, "mario")
    assert (r["versione"], r["esito"], [x["fase"] for x in r["report"]]) == (1, esito, ["is", "oos"])
    assert modello.stato_replica(modello.replica(conn, SLUG, 1)) == segno
    assert _righe(conn) == righe and _stato(conn) == stato          # niente versione, giudizio, verdetto; non ferma
    e = st.eventi(conn, SLUG)[-1]
    assert (e["kind"], e["autore"], e["versione"], e["sha256"]) == ("replica_python", "mario", 1, st.sha(STRATEGIA))
    assert e["ts"] and e["parametri"] == {"EntryTime": 930} and e["dati"][0]["sha256"] == "abc"
    assert catena.verifica(conn, "storico")["ok"]


def test_se_il_motore_non_parte_o_il_python_cambia_non_si_scrive(conn, monkeypatch):
    _storico(conn)
    n = len(st.eventi(conn, SLUG))
    _motore(monkeypatch, errore="manca il file")
    with pytest.raises(st.Rifiutata, match="il motore non è partito"):
        ps.registra_replica(conn, SLUG, "mario")
    assert len(st.eventi(conn, SLUG)) == n

    fatto = []

    def cambia():
        if not fatto:
            fatto.append(ps._nuova_versione(conn, SLUG, STRATEGIA + "\n# altro\n", "prova.py", MOTORE, [], "test"))
    _motore(monkeypatch, intanto=cambia)
    with pytest.raises(st.Rifiutata, match="il python è cambiato"):
        ps.registra_replica(conn, SLUG, "mario")
    assert not [e for e in st.eventi(conn, SLUG) if e["kind"] == "replica_python"]


def test_la_versione_nuova_non_eredita_e_si_torna_indietro(conn, monkeypatch):
    _storico(conn)
    _motore(monkeypatch)
    ps.registra_replica(conn, SLUG, "mario")
    with pytest.raises(st.Rifiutata, match="è già il python in vigore"):
        ps.attacca(conn, SLUG, STRATEGIA, "prova.py", MOTORE)
    ps.attacca(conn, SLUG, STRATEGIA + "\n# pct1\n", "altro.py", MOTORE)
    assert modello.stato_replica(modello.replica(conn, SLUG, 2)) == "ok"

    _motore(monkeypatch, punti=5)                               # indietro anche se la replica non torna: si vede
    k = ps.torna_a(conn, SLUG, 1)
    assert (k["versione"], k["testo"]) == (3, STRATEGIA)
    assert modello.stato_replica(modello.replica(conn, SLUG, 3)) == "non superata"
    assert modello.stato_replica(modello.replica(conn, SLUG, 1)) == "ok"      # la storia resta


def test_api_e_client_chi_puo_chiederla(client, db_url, monkeypatch):
    with db.connetti(db_url) as c:
        _storico(c)
    _motore(monkeypatch)
    url = f"/api/strategie/{SLUG}/replica-python"
    assert client.post(url, headers=h(AGENTE)).status_code == 403
    r = client.post(url, headers=h(GIUDICE), json={"esito": "non ok"})          # l'esito non lo dice chi chiede
    assert r.status_code == 201 and r.json()["esito"] == "ok"
    assert client.post(url, headers=h(MARIO)).status_code == 201
    visti = client.get(f"/api/strategie/{SLUG}", headers=h(AGENTE)).json()["cronologia"]
    voce = [e for e in visti if e["kind"] == "replica_python"]
    assert voce and "replica" not in voce[0] and "scarto" not in json.dumps(voce)   # l'agente non vede numeri
    assert client.post("/api/strategie/nessuna/replica-python", headers=h(MARIO)).status_code == 404
