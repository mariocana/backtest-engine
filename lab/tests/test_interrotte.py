"""Run rimaste a metà per un riavvio (lab/run.py, 28/12/2026)."""
from __future__ import annotations

import psycopg
import pytest

from lab import catena, run, strategie as st
from lab.tests import aiuti
from lab.tests.test_cancelli import _is_fatta, _is_valido, _spec
from lab.tests.test_run import dati, lab  # noqa: F401  (fixture)


def _a_metà(conn, rid):
    """Presa da un processo che non c'è più: la riga di presa e nessun lock."""
    conn.execute("INSERT INTO run_presa (run_id, lavoratore) VALUES (%s, 'morto')", (rid,))


def _voce(conn, rid):
    return next(v for v in catena.voci(conn, "registro") if v["kind"] == "run" and v["run_id"] == rid)


def test_si_chiude_subito_e_si_rifà_una_volta_sola(lab):
    aiuti.meccanica(lab, "prova_run")
    prima = run.chiedi(lab, "prova_run", "misura", "agente")["id"]
    _a_metà(lab, prima)                                          # appena presa: non si aspetta il timeout
    assert run.recupera_interrotte(lab) == 1
    f, seconda = run.leggi(lab, prima), run.elenco(lab, "prova_run")[-1]
    assert f["stato"] == "errore" and f["errore"] == f"interrotta: rifatta da sola nella run #{seconda['id']}"
    assert (seconda["tipo"], seconda["autore"], seconda["stato"]) == ("misura", "agente", "in coda")
    assert _voce(lab, seconda["id"])["rilancio_di"] == prima
    assert run.recupera_interrotte(lab) == 0                     # niente doppioni
    _a_metà(lab, seconda["id"])                                  # cade di nuovo: basta
    assert run.recupera_interrotte(lab) == 1
    assert "va richiesta a mano" in run.leggi(lab, seconda["id"])["errore"]
    assert run.elenco(lab, "prova_run")[-1]["id"] == seconda["id"]


def test_chi_la_sta_eseguendo_non_si_tocca_e_la_run_non_gira_due_volte(lab, db_url):
    aiuti.meccanica(lab, "prova_run")
    rid = run.chiedi(lab, "prova_run", "misura", "mario")["id"]
    with psycopg.connect(db_url, autocommit=True) as altro:
        assert run.prendi(altro, "vivo") == rid
        assert run.recupera_interrotte(lab) == 0 and run.prendi(lab, "secondo") is None
        assert run.leggi(lab, rid)["stato"] == "in corso"
    assert run.recupera_interrotte(lab) == 1                     # il processo è morto: il lock è caduto


def test_un_solo_esito_anche_se_il_vecchio_lavoratore_finisce_dopo(lab):
    aiuti.meccanica(lab, "prova_run")
    rid = run.chiedi(lab, "prova_run", "misura", "mario")["id"]
    _a_metà(lab, rid)
    run.recupera_interrotte(lab)
    r = run._chiudi(lab, rid, {"ok": True, "metriche": {"trade": 1}}, None, 1.0, [])
    assert r["stato"] == "errore" and "interrotta" in r["errore"]
    assert lab.execute("SELECT count(*) FROM run_esito WHERE run_id = %s", (rid,)).fetchone()[0] == 1


def test_l_oos_interrotto_non_si_rilancia(lab, monkeypatch):
    _is_valido(monkeypatch)
    _spec(lab)
    aiuti.meccanica(lab, "prova_run")
    _is_fatta(lab)
    aiuti.revisione(lab, "prova_run")
    rid = run.chiedi(lab, "prova_run", "oos", "mario")["id"]
    _a_metà(lab, rid)
    quante = len(run.elenco(lab, "prova_run"))
    assert run.recupera_interrotte(lab) == 1
    f = run.leggi(lab, rid)
    assert "l'OOS non si rifà da solo" in f["errore"] and "a mano" in f["errore"]
    assert len(run.elenco(lab, "prova_run")) == quante and run.esegui_prossima(lab) is None


def test_un_cancello_che_nel_frattempo_non_passa_ferma_il_rilancio(lab):
    aiuti.meccanica(lab, "prova_run")
    rid = run.chiedi(lab, "prova_run", "misura", "mario")["id"]
    _a_metà(lab, rid)
    st.uccidi(lab, "prova_run", "user", "basta", "mario")
    run.recupera_interrotte(lab)
    assert "non rifatta" in run.leggi(lab, rid)["errore"]
