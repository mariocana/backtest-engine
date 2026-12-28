"""Accanto a «sopra i minimi»: quante idee sono state misurate nel mese e quante sono passate (28/12/2026)."""
from __future__ import annotations

import datetime as dt

from lab import catena, run
from lab.cliente import _soglie_righe
from lab.tests import aiuti
from lab.tests.test_run import dati, lab  # noqa: F401  (fixture)


def _voce(conn, idea, ts, **kw):
    """Una voce measure con l'ora che si vuole."""
    class Ora(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return dt.datetime.fromisoformat(ts)

    vera, catena.datetime = catena.datetime, Ora
    try:
        catena.aggiungi(conn, "registro", "measure", {"idea": idea, "run_id": 1, **kw})
    finally:
        catena.datetime = vera


def test_conta_le_idee_una_volta_nel_loro_mese(conn):
    _voce(conn, "a", "2026-12-01T10:00:00+00:00", sopra_per=[], sotto_soglia=["x"])
    _voce(conn, "a", "2026-12-02T10:00:00+00:00", sopra_per=["prop"], sotto_soglia=[])      # rifatta: la stessa idea
    _voce(conn, "a", "2026-12-03T10:00:00+00:00", sopra_per=[], sotto_soglia=["x"])
    _voce(conn, "b", "2026-12-04T10:00:00+00:00", sopra_per=[], sotto_soglia=["x"])
    _voce(conn, "c", "2026-12-05T10:00:00+00:00", sotto_soglia=[])                           # voci di prima: solo sotto_soglia
    _voce(conn, "d", "2026-12-05T10:00:00+00:00", sotto_soglia=["x"])
    _voce(conn, "e", "2026-11-30T23:00:00+00:00", sopra_per=["live"])
    assert run.misurate_e_passate(conn, "registro", "2026-12") == {"mese": "2026-12", "provate": 4, "passate": 2}
    assert run.misurate_e_passate(conn, "registro", "2026-11") == {"mese": "2026-11", "provate": 1, "passate": 1}
    assert run.misurate_e_passate(conn, "prova", "2026-12") == {"mese": "2026-12", "provate": 0, "passate": 0}


def test_il_client_lo_scrive_accanto_all_esito():
    n = {"mese": "2026-12", "provate": 620, "passate": 28}
    sopra, conto = _soglie_righe({"sopra_per": ["prop", "live"], "sotto_soglia": [], "nel_mese": n})
    assert sopra == "  sopra i minimi di: prop, live"
    assert "dicembre 2026: idee misurate 620, sopra i minimi 28" in conto and "per caso" in conto
    assert _soglie_righe({"sopra_per": [], "sotto_soglia": ["prop: t basso"]}) == ["  sotto i minimi: prop: t basso"]
    assert _soglie_righe({}) == []


def test_una_run_di_misura_porta_il_conto_del_suo_mese(lab):  # noqa: F811
    aiuti.meccanica(lab, "prova_run")
    run.chiedi(lab, "prova_run", "misura", "agente")
    f = run.esegui_prossima(lab, "test")
    m = run.con_la_misura(lab, f)["misura"]
    assert m["nel_mese"]["provate"] == 1 and m["nel_mese"]["passate"] == int(bool(m["sopra_per"]))
    assert "misura" not in run.per_ruolo(f, "agente")
