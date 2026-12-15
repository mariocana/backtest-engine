"""Il modello in avanti (fase 1 del piano del live, lab/modello.py): le voci dalla storia del book, il giro sui
dati nuovi, il passato che non cambia in silenzio, la posizione aperta, la tabella in sola aggiunta."""
import datetime as dt
import os

import psycopg
import pytest

from lab import impostazioni, modello, run, strategie as st
from lab.tests.test_run import MOTORE, STRATEGIA, dati, lab, scrivi_csv  # noqa: F401  (fixture)


@pytest.fixture(autouse=True)
def _visti_puliti():
    modello._VISTI.clear()                      # i controlli in memoria del thread: un database nuovo per test
    yield
    modello._VISTI.clear()


def _book(conn, deciso_il, voci, base):
    corpo = {"prop": "lucidflex_50k", "deciso_il": deciso_il, "strategie": voci}
    return impostazioni.salva(conn, "book", corpo, "prova", "mario", base)


def _giri(conn, slug):
    return conn.execute("SELECT g.id, g.esito, g.al, g.trade, g.cambiati, g.aperti, g.fino FROM modello_giro g "
                        "JOIN modello m ON m.id = g.modello_id WHERE m.slug = %s ORDER BY g.id", (slug,)).fetchall()


def test_il_modello_gira_dal_giorno_d_ingresso_e_non_si_rifà_senza_dati_nuovi(lab):
    _book(lab, "2024-01-10", [{"slug": "prova_run", "micro": 1}], 0)
    assert modello.voci(lab) == [{"slug": "prova_run", "dal": "2024-01-10", "fino": None}]

    r = modello.aggiorna(lab)
    assert [x["esito"] for x in r] == ["ok"]
    (gid, esito, al, n, cambiati, aperti, fino), = _giri(lab, "prova_run")
    tr = modello.trade(lab, gid)
    assert n == len(tr) > 10 and all(t["t_in"] >= "2024-01-10" for t in tr)
    assert al == dt.date(2024, 1, 30)                 # l'ultimo giorno dei dati (31/01) può essere parziale
    assert all(t["punti"] == pytest.approx((t["p_out"] - t["p_in"]) * t["lato"] * t["qta"]) for t in tr)
    m = modello.elenco(lab)[0]
    assert m["replica"]["registrata"] is False and m["dal"] == "2024-01-10" and m["codice_versione"] == 1

    assert [x["esito"] for x in modello.aggiorna(lab)] == ["uguale"]       # stessi dati: niente giro
    assert len(_giri(lab, "prova_run")) == 1
    r = modello.aggiorna(lab, forza=True)                                   # rifatto: stessi trade, niente giro
    assert [(x["esito"], x["motivo"]) for x in r] == [("uguale", "dati nuovi, stessi trade")]
    assert len(_giri(lab, "prova_run")) == 1


def test_un_file_nuovo_con_gli_stessi_trade_non_scrive_un_giro(lab, dati):
    """Il recente arriva ogni ora: se i trade, l'ultimo giorno e la posizione aperta non cambiano, niente giro."""
    _book(lab, "2024-01-10", [{"slug": "prova_run", "micro": 1}], 0)
    modello.aggiorna(lab)
    f = dati / "multicharts" / "NQ_1min.csv"
    f.write_text(f.read_text() + "20240131,1501,1,1,1,1,1\n")     # una barra in più nell'ultimo giorno (parziale)
    os.utime(f, (f.stat().st_atime, f.stat().st_mtime + 5))
    r = modello.aggiorna(lab)
    assert [(x["esito"], x["motivo"]) for x in r] == [("uguale", "dati nuovi, stessi trade")]
    assert len(_giri(lab, "prova_run")) == 1
    assert [x["motivo"] for x in modello.aggiorna(lab)] == ["dati e book come prima"]   # e non si rifà


def test_dati_nuovi_allungano_il_modello_e_un_passato_diverso_si_vede(lab, dati):
    _book(lab, "2024-01-10", [{"slug": "prova_run", "micro": 1}], 0)
    modello.aggiorna(lab)
    n0 = _giri(lab, "prova_run")[0][3]

    scrivi_csv(dati / "multicharts" / "NQ_1min.csv", giorni=30)    # stesso seme: gli stessi giorni, più altri
    assert [x["esito"] for x in modello.aggiorna(lab)] == ["ok"]
    _, _, al, n, cambiati, _, _ = _giri(lab, "prova_run")[-1]
    assert n > n0 and al > dt.date(2024, 1, 30) and cambiati == []

    f = dati / "multicharts" / "NQ_1min.csv"
    scrivi_csv(f, giorni=30, seme=99)                    # il passato riscritto (un rollover riesportato)
    os.utime(f, (f.stat().st_atime, f.stat().st_mtime + 5))   # l'impronta locale si fida di dimensione e data
    assert [x["esito"] for x in modello.aggiorna(lab)] == ["cambiato"]
    cambiati = _giri(lab, "prova_run")[-1][4]
    assert cambiati and "punti" in cambiati[0]

    with pytest.raises(psycopg.errors.RaiseException):                   # in sola aggiunta
        lab.execute("DELETE FROM modello_trade")


def test_chi_esce_dal_book_si_ferma_e_chi_non_ha_python_si_salta(lab):
    st.crea(lab, "prova_due", "Seconda prova", "user", "intraday", "NQ")
    _book(lab, "2024-01-10", [{"slug": "prova_run", "micro": 1}], 0)
    _book(lab, "2024-01-20", [{"slug": "prova_due", "micro": 1, "deroga": "prova"}], 1)
    assert modello.voci(lab) == [{"slug": "prova_run", "dal": "2024-01-10", "fino": "2024-01-20"},
                                 {"slug": "prova_due", "dal": "2024-01-20", "fino": None}]
    r = {x["slug"]: x for x in modello.aggiorna(lab) if x["tipo"] == "book"}
    assert r["prova_run"]["esito"] == "ok"
    assert r["prova_due"]["esito"] == "saltato" and "python" in r["prova_due"]["motivo"]
    gid, _, al, _, _, _, fino = _giri(lab, "prova_run")[0]
    assert al == dt.date(2024, 1, 19) and fino == dt.date(2024, 1, 20)
    assert all(t["t_out"] < "2024-01-20" for t in modello.trade(lab, gid))
    assert modello.aggiorna(lab)[0]["motivo"] == "uscita dal book: modello chiuso"


def test_la_posizione_aperta_resta_fuori_dai_trade(lab, monkeypatch):
    _book(lab, "2024-01-10", [{"slug": "prova_run", "micro": 1}], 0)
    chiuso = {"t_in": "2024-01-10T09:30:00", "lato": 1, "qta": 1, "p_in": 100.0, "t_out": "2024-01-10T14:00:00",
              "p_out": 102.5, "nome_out": "P.X"}
    aperto = {"t_in": "2024-01-30T09:30:00", "lato": -1, "qta": 2, "p_in": 110.0, "t_out": "2024-01-30T15:00:00",
              "p_out": 108.0, "nome_out": "FINE"}
    monkeypatch.setattr(run, "in_processo", lambda req, sim, pref: (
        {"ok": True, "al": "2024-01-30", "trade": [chiuso], "aperti": [aperto]}, [{"nome": "NQ_1min.csv"}], []))
    modello.aggiorna(lab)
    gid, esito, _, n, _, aperti, _ = _giri(lab, "prova_run")[0]
    assert (esito, n, aperti) == ("ok", 1, [aperto])
    assert modello.trade(lab, gid)[0]["punti"] == 2.5

    monkeypatch.setattr(run, "in_processo", lambda req, sim, pref: ({"ok": False, "errore": "bug"}, None, []))
    assert modello.aggiorna(lab, forza=True)[0]["esito"] == "errore"
    assert modello.elenco(lab)[0]["ultimo_buono"] == gid             # l'errore non cancella l'ultimo buono


def _finto(monkeypatch, trade=()):
    monkeypatch.setattr(run, "in_processo", lambda req, sim, pref: (
        {"ok": True, "al": "2024-02-28", "trade": [dict(t) for t in trade], "aperti": []}, [{"nome": "NQ_1min.csv"}], []))


T1 = {"t_in": "2024-02-05T09:30:00", "lato": 1, "qta": 1, "p_in": 100.0, "t_out": "2024-02-05T14:00:00",
      "p_out": 101.0, "nome_out": "P.X"}


def test_la_panchina_parte_da_domani_e_dall_uscita_dal_book(lab, monkeypatch):
    monkeypatch.setattr(modello, "_domani", lambda: dt.date(2024, 2, 1))
    assert modello.voci_panchina(lab) == [{"slug": "prova_run", "dal": "2024-02-01", "fino": None, "tipo": "panchina"}]
    _finto(monkeypatch, [T1])
    r = modello.aggiorna(lab)
    assert [(x["slug"], x["tipo"], x["esito"]) for x in r] == [("prova_run", "panchina", "ok")]
    monkeypatch.setattr(modello, "_domani", lambda: dt.date(2024, 3, 1))      # il giorno dopo: la panchina resta
    assert modello.voci_panchina(lab)[0]["dal"] == "2024-02-01"
    # entra nel book: la panchina si ferma il giorno dell'ingresso, e il book ha un modello suo
    _book(lab, "2024-02-10", [{"slug": "prova_run", "micro": 1}], 0)
    assert modello.voci_panchina(lab) == [{"slug": "prova_run", "dal": "2024-02-01", "fino": "2024-02-10", "tipo": "panchina"}]
    # esce dal book: la panchina riparte dall'uscita (dopo domani) o da domani (dopo l'uscita)
    st.crea(lab, "prova_due", "Seconda prova", "user", "intraday", "NQ")
    _book(lab, "2024-02-20", [{"slug": "prova_due", "micro": 1, "deroga": "prova"}], 1)
    monkeypatch.setattr(modello, "_domani", lambda: dt.date(2024, 2, 15))
    assert modello.voci_panchina(lab)[0]["dal"] == "2024-02-20"
    monkeypatch.setattr(modello, "_domani", lambda: dt.date(2024, 2, 25))
    assert modello.voci_panchina(lab)[0]["dal"] == "2024-02-25"


def test_la_panchina_non_entra_nei_conti_ne_nel_dal_vivo_e_non_si_scontra_col_book(lab, monkeypatch):
    from lab import dal_vivo, trade_reali
    _book(lab, "2024-02-01", [{"slug": "prova_run", "micro": 1}], 0)
    _book(lab, "2024-02-10", [{"slug": "prova_run", "micro": 1}], 1)
    _finto(monkeypatch, [T1])
    monkeypatch.setattr(modello, "_domani", lambda: dt.date(2024, 2, 1))
    modello.aggiorna(lab)
    # una panchina con lo stesso slug e lo stesso dal del modello del book: due righe, non una
    k = st.codice(lab, "prova_run", "python")
    mb = modello._modello(lab, "prova_run", k, "2024-02-01")
    mp = modello._modello(lab, "prova_run", k, "2024-02-01", "panchina")
    assert mb != mp and modello._modello(lab, "prova_run", k, "2024-02-01", "panchina") == mp
    assert [m["modello_id"] for m in trade_reali._modelli(lab, ["prova_run"])["prova_run"]] == [mb]
    assert [mid for _, mid, _ in dal_vivo._attuali(lab)] == [mb]
    assert [x["modello_id"] for x in modello.panchina(lab)] == [mp]
    assert sorted((x["tipo"], x["modello_id"]) for x in modello.panchina(lab, ("book", "panchina"))) == \
        [("book", mb), ("panchina", mp)]


def test_un_errore_della_panchina_non_ferma_il_book(lab, monkeypatch):
    st.crea(lab, "prova_due", "Seconda prova", "user", "intraday", "NQ")
    _book(lab, "2024-02-01", [{"slug": "prova_due", "micro": 1, "deroga": "prova"}], 0)
    vero = modello._gira

    def rotto(conn, voce, forza, dati):
        if voce.get("tipo") == "panchina":
            raise RuntimeError("una strategia vecchia che non gira")
        return vero(conn, voce, forza, dati)
    monkeypatch.setattr(modello, "_gira", rotto)
    monkeypatch.setattr(modello, "_domani", lambda: dt.date(2024, 2, 1))
    r = modello.aggiorna(lab)
    assert [(x["slug"], x["tipo"], x["esito"]) for x in r] == [("prova_due", "book", "saltato"),
                                                               ("prova_run", "panchina", "errore")]
    assert "non gira" in r[1]["motivo"]


def test_i_numeri_della_panchina_per_micro(lab, monkeypatch):
    monkeypatch.setattr(modello, "_domani", lambda: dt.date(2024, 2, 1))
    _finto(monkeypatch, [T1, T1 | {"t_in": "2024-02-06T09:30:00", "t_out": "2024-02-06T14:00:00", "p_out": 99.0}])
    modello.aggiorna(lab)
    (p,) = modello.panchina(lab)
    assert (p["slug"], p["mercato"], p["dal"], p["trade"], p["esito"]) == ("prova_run", "NQ", "2024-02-01", 2, "ok")
    assert "llr" not in p                                          # la panchina non promuove: niente test sequenziale
    assert p["netto"] == round(-2 * p["costo_micro"], 2)           # +1 e -1 punto: restano i costi


def test_il_confronto_in_avanti_c_e_solo_per_chi_ha_un_oos_e_il_book_non_lo_vede(lab, monkeypatch):
    """La panchina con un OOS ha il suo confronto (stesse righe, stessa tabella); senza OOS niente riga, e il confronto
    della panchina non entra in elenco() che alimenta live e sentinella."""
    from lab import dal_vivo
    monkeypatch.setattr(modello, "_domani", lambda: dt.date(2024, 2, 1))
    _finto(monkeypatch, [T1])
    modello.aggiorna(lab)
    (mp,) = [m["modello_id"] for m in modello.panchina(lab)]
    monkeypatch.setattr(impostazioni, "ultima", lambda c, t: {"versione": 1, "corpo": {"destinazioni": {}}})

    def senza(*a, **k):
        raise dal_vivo.SenzaBase("prova_run: nessun OOS di riferimento")
    monkeypatch.setattr(dal_vivo, "calcola", senza)
    assert dal_vivo.aggiorna(lab) == [] and dal_vivo.per_modelli(lab, [mp]) == {}

    x = {"slug": "prova_run", "trade": 1, "stato": "rodaggio", "soglie": {"finestra_trade": 20}, "oos": {"nome_file": "o.xlsx"},
         "riepilogo": {"vivo": {"netto": 5.0}}, "finestre": [{"n": 20, "vivo": 5.0, "percentile": 40.0}],
         "finestra": {"n": 20}, "drawdown": {"attuale": 0.0}, "ventaglio": {"percentile": 55.0}}
    monkeypatch.setattr(dal_vivo, "calcola", lambda *a, **k: dict(x))
    assert dal_vivo.aggiorna(lab) == [{"slug": "prova_run", "stato": "rodaggio", "errore": None, "tipo": "panchina"}]
    assert dal_vivo.aggiorna(lab) == []                                   # stesso giro, stesso perimetro: non si rifà
    r = dal_vivo.per_modelli(lab, [mp])[mp]
    assert r["stato"] == "rodaggio" and r["finestra"]["percentile"] == 40.0 and r["ventaglio"] == 55.0 and "dettagli" not in r
    assert dal_vivo.per_modelli(lab, [mp], con_dettagli=True)[mp]["dettagli"]["oos"]["nome_file"] == "o.xlsx"
    assert dal_vivo.per_modelli(lab, [mp + 99]) == {}
    assert dal_vivo.elenco(lab)["strategie"] == []
