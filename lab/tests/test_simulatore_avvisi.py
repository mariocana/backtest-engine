"""Gli avvisi del simulatore (28/12/2026): replica non ok al lancio e oggi, periodi che non coincidono, periodi
senza giorni in comune rifiutati. Il calcolo non cambia (test_simulatore.py)."""
import datetime as dt

import pytest

from lab import archivio, catena, numeri, simulatore, storico
from lab import strategie as st
from lab.semina import TRADING_LAB, semina
from lab.strategie import Rifiutata

BOOK = ("drift_pullback", "overnight_bias_orb")
serve_lo_storico = pytest.mark.skipif(not archivio.disponibile(),
                                      reason="servono i report di multicharts/strategies (sul disco o nel Lab)")


def test_periodo_dichiarato():
    p = numeri.periodo
    assert p({"Finestra": "2025-01-01 -> 2026-12-23", "Start Date": "2025-01-08 08:46:00"},
             "2025-01-08", "2026-12-22") == ("2025-01-01", "2026-12-23")
    mc = {"Start Date": "2025-01-03 10:31:00", "End Date": "2026-12-08 15:24:00",
          "TradeStartEL": "1250101", "TradeEndEL": "1261231"}
    assert p(mc, "2025-01-03", "2026-12-08") == ("2025-01-01", "2026-12-31")
    assert p(mc, "2025-01-03", "2026-12-08", dt.date(2026, 12, 9)) == ("2025-01-01", "2026-12-09")   # export prima
    # TradeEndEL lontana dall'ultimo dato: il grafico non ci arriva
    assert p(mc | {"TradeEndEL": "1301231", "TradeStartEL": "0"}, "2025-01-03", "2026-12-08") == ("2025-01-03", "2026-12-08")
    assert p({}, "2025-02-03", "2025-03-04") == ("2025-02-03", "2025-03-04")


def test_avvisi_periodo():
    d = dt.date
    uguali = {"a": (d(2025, 1, 1), d(2026, 1, 1)), "b": (d(2025, 1, 6), d(2025, 12, 29))}
    assert simulatore.avvisi_periodo(uguali) == []                       # qualche giorno non è un buco
    diversi = {"a": (d(2025, 1, 1), d(2026, 12, 23)), "b": (d(2025, 1, 1), d(2026, 10, 15))}
    testo = " ".join(simulatore.avvisi_periodo(diversi))
    assert "dal 01/01/2025 al 15/10/2026" in testo and "dal 16/10/2026 al 23/12/2026 solo a" in testo
    assert simulatore.avvisi_periodo(diversi, al="2026-10-15") == []     # la finestra taglia già alla parte comune
    fuori = simulatore.avvisi_periodo(diversi, dal="2026-11-01")
    assert fuori[0] == "b: nessun giorno nella finestra scelta" and any("solo a" in x for x in fuori)


@pytest.fixture
def lab(conn):
    semina(conn, TRADING_LAB)
    storico.importa(conn, storico.piano([v for v in storico.MANIFESTO if v.slug in BOOK]))
    return conn


def _replica(conn, slug, fase, esito):
    with conn.transaction():
        catena.aggiungi(conn, st.strategia(conn, slug)["catena"], "replica",
                        {"idea": slug, "giudizio_id": 0, "fase": fase, "esito": esito})


@serve_lo_storico
def test_replica_al_lancio_e_oggi(lab):
    _replica(lab, "drift_pullback", "oos", "non ok")
    s = simulatore.chiedi(lab, {"strategie": [{"slug": x} for x in BOOK]}, "mario")     # avvisa, non blocca
    a, b = s["affidabilita"]["strategie"]
    assert a["replica"] == "replica non ok (OOS) · è la fase usata qui" and b["replica"] is None
    assert a["dal"] and a["al"]
    prima = s["richiesta"]
    _replica(lab, "drift_pullback", "oos", "ok")             # conta l'ultima; lo stato di allora resta
    _replica(lab, "overnight_bias_orb", "is", "non ok")      # ferma per una replica di un'altra fase
    d = simulatore.leggi(lab, s["id"])
    a, b = d["affidabilita"]["strategie"]
    assert a["replica"] == "al lancio la replica non era ok (OOS); oggi è a posto · è la fase usata qui"
    assert b["replica"] == "oggi la replica non è ok (IS); al lancio non risultava"
    assert d["richiesta"] == prima and "affidabilita" not in prima
    assert "affidabilita" not in simulatore.elenco(lab)[0]


@serve_lo_storico
def test_periodi_senza_giorni_in_comune(lab):
    is_dpb = st.rappresentativi(lab, "drift_pullback", st.eventi(lab, "drift_pullback"))["is"]
    with pytest.raises(Rifiutata, match="non si sovrappongono: drift_pullback .*overnight_bias_orb"):
        simulatore.chiedi(lab, {"strategie": [{"slug": "drift_pullback", "report_id": is_dpb},
                                              {"slug": "overnight_bias_orb"}]}, "mario")
    assert simulatore.elenco(lab) == []
