"""I trade chiusi che cambiano fra un giro e l'altro del modello in avanti (lab/modello.py, 28/12/2026)."""
from __future__ import annotations

import os

from lab import modello
from lab.tests.test_modello import _book, _giri, _visti_puliti  # noqa: F401  (fixture)
from lab.tests.test_run import dati, lab, scrivi_csv  # noqa: F401  (fixture)


def t(t_in, t_out, p_in=100.0, p_out=101.0, lato=1, nome="X"):
    return {"t_in": t_in, "lato": lato, "qta": 1, "p_in": p_in, "t_out": t_out, "p_out": p_out, "nome_out": nome}


def tipi(diff):
    return [(d["tipo"], d["vecchio_difetto"]) for d in diff]


def test_uscita_oltre_la_finestra_è_un_uscita_cambiata_non_un_trade_sparito():
    d, = modello.confronta([t("2026-12-14T10:00:00", "2026-12-14T11:00:00")],
                           [t("2026-12-14T10:00:00", "2026-12-15T09:00:00", p_out=105.0)], "2026-12-14")
    assert (d["tipo"], d["vecchio_difetto"]) == ("uscita", False)
    assert d["prima"] == {"t_out": "2026-12-14T11:00:00", "p_out": 101.0, "qta": 1, "punti": 1.0}
    assert (d["dopo"]["t_out"], d["dopo"]["p_out"], d["dopo"]["punti"]) == ("2026-12-15T09:00:00", 105.0, 5.0)
    assert "uscita 2026-12-14T11:00 → 2026-12-15T09:00, prezzo 101.00 → 105.00" in modello._testo(d)


def test_sparito_nuovo_e_riaperto():
    prima = [t("2026-12-14T10:00:00", "2026-12-14T11:00:00")]
    assert tipi(modello.confronta(prima, [], "2026-12-14")) == [("sparito", False)]
    assert tipi(modello.confronta([], prima, "2026-12-14")) == [("nuovo", False)]
    aperto = [t("2026-12-14T10:00:00", "2026-12-15T11:00:00", nome="FINE")]
    assert tipi(modello.confronta(prima, [], "2026-12-14", aperti_ora=aperto)) == [("riaperto", False)]


def test_oro_uscita_fra_la_mezzanotte_di_new_york_e_il_taglio_non_è_un_cambiamento():
    """ore=1: i dati fino al 23/12 arrivano all'1:00 di New York del 24."""
    tr = [t("2026-12-23T20:00:00", "2026-12-24T00:30:00")]
    assert modello.confronta(tr, tr, "2026-12-23", ore=1) == []
    assert modello.taglio("2026-12-23", 1) == "2026-12-24T01:00"


def test_vecchio_difetto_si_distingue_da_un_cambiamento_vero():
    vecchio = [t("2026-12-23T17:10:00", "2026-12-24T00:00:00", nome="EOD")]
    dopo = [t("2026-12-23T17:10:00", "2026-12-24T12:15:00", p_out=110.0, nome="EOD")]
    assert tipi(modello.confronta(vecchio, dopo, "2026-12-23", al_ora="2026-12-24")) == [("uscita", True)]
    aperto = [t("2026-12-23T17:10:00", "2026-12-24T00:00:00", nome="FINE")]
    d, = modello.confronta(vecchio, [], "2026-12-23", aperti_ora=aperto)
    assert (d["tipo"], d["vecchio_difetto"]) == ("riaperto", True)
    assert "non è un cambiamento" in modello._testo(d)
    # oro: la chiusura provvisoria è all'1:00 di New York
    oro = [t("2026-12-24T00:30:00", "2026-12-24T01:00:00", nome="EOD")]
    dopo = [t("2026-12-24T00:30:00", "2026-12-24T09:00:00", nome="X")]
    assert tipi(modello.confronta(oro, dopo, "2026-12-23", ore=1, al_ora="2026-12-24")) == [("uscita", True)]
    # non è il difetto: non era "EOD", non era sul taglio, o il trade è sparito del tutto
    assert tipi(modello.confronta([t("2026-12-23T17:10:00", "2026-12-24T00:00:00")], [], "2026-12-23",
                                  aperti_ora=aperto)) == [("riaperto", False)]
    presto = [t("2026-12-23T10:00:00", "2026-12-23T16:00:00", nome="EOD")]
    assert tipi(modello.confronta(presto, [t("2026-12-23T10:00:00", "2026-12-23T16:00:00", p_out=90.0)],
                                  "2026-12-23")) == [("uscita", False)]
    assert tipi(modello.confronta(vecchio, [], "2026-12-23")) == [("sparito", False)]


def test_la_barra_tagliata_a_metà_non_è_un_cambiamento():
    """Il minuto delle 00:00 è del giorno dopo: un'uscita in chiusura su quella barra cambia solo prezzo."""
    x = [t("2026-12-23T22:00:00", "2026-12-24T00:00:00", p_out=101.0)]
    y = [t("2026-12-23T22:00:00", "2026-12-24T00:00:00", p_out=101.25)]
    assert modello.confronta(x, y, "2026-12-23", al_ora="2026-12-24") == []


def test_un_trade_aperto_che_poi_si_chiude_non_è_nuovo():
    aperto = [t("2026-12-23T17:10:00", "2026-12-23T23:00:00", nome="FINE")]
    chiuso = [t("2026-12-23T17:10:00", "2026-12-23T23:30:00")]
    assert modello.confronta([], chiuso, "2026-12-23", aperti_prima=aperto) == []


def test_il_modello_che_si_accorcia_non_perde_trade():
    tr = [t("2026-12-14T10:00:00", "2026-12-14T11:00:00"), t("2026-12-18T10:00:00", "2026-12-18T11:00:00")]
    assert modello.confronta(tr, tr[:1], "2026-12-18", al_ora="2026-12-15") == []


def _rifai(dati, **kw):
    f = dati / "multicharts" / "NQ_1min.csv"
    scrivi_csv(f, **kw)
    os.utime(f, (f.stat().st_atime, f.stat().st_mtime + 5))


def test_il_cambiamento_resta_visibile_dopo_i_giri_ok(lab, dati):
    _book(lab, "2024-01-10", [{"slug": "prova_run", "micro": 1}], 0)
    modello.aggiorna(lab)
    _rifai(dati, giorni=30, seme=99)
    assert [x["esito"] for x in modello.aggiorna(lab)] == ["cambiato"]
    mid = modello.elenco(lab)[0]["id"]
    storia = modello.storia_cambiati(lab, mid)
    assert storia and all(d["tipo"] == "uscita" and d["il"] and d["prima"] != d["dopo"] for d in storia)
    gid = storia[0]["giro_id"]
    _rifai(dati, giorni=34, seme=99)                      # giorni in più, passato uguale
    assert [x["esito"] for x in modello.aggiorna(lab)] == ["ok"]
    assert _giri(lab, "prova_run")[-1][4] == []
    assert modello.storia_cambiati(lab, mid) == storia and storia[0]["giro_id"] == gid
    riga, = modello.panchina(lab, ("book",))
    assert riga["esito"] == "ok" and riga["cambiati"] == storia


def test_un_falso_allarme_già_scritto_non_si_mostra(lab):
    """I giri salvati non si toccano: la lista si ricalcola dai trade."""
    _book(lab, "2024-01-10", [{"slug": "prova_run", "micro": 1}], 0)
    modello.aggiorna(lab)
    mid = modello.elenco(lab)[0]["id"]
    (gid,) = lab.execute(
        "INSERT INTO modello_giro (modello_id, al, commit_motore, esito, cambiati) SELECT modello_id, al, 'x', "
        "'cambiato', '[\"vecchio messaggio\"]' FROM modello_giro WHERE modello_id = %s RETURNING id", (mid,)).fetchone()
    lab.execute("INSERT INTO modello_trade SELECT %s, n, lato, qta, t_in, p_in, t_out, p_out, nome_out, punti "
                "FROM modello_trade WHERE giro_id <> %s", (gid, gid))
    assert modello.storia_cambiati(lab, mid) == []
