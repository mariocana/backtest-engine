"""I conti nel Lab (02/12/2026): le versioni, i file, i totali e chi li vede.

Il conto DPB è quello vero dell'archivio multicharts/live (importato il 02/12, cartella eliminata l'08/12): qui si
riapre con gli stessi numeri e sei file finti con gli stessi nomi."""
import pytest
from fastapi.testclient import TestClient

from lab import archivio
from lab import catena, conti, impostazioni, storico
from lab.semina import TRADING_LAB, semina
from lab.strategie import Doppione, NonTrovata, Rifiutata

pytestmark = pytest.mark.skipif(not archivio.disponibile(), reason="servono i report di MultiCharts nel Lab")
M, A = "m" * 32, "a" * 32
DPB = "2026-10-26_lucidflex50k_dpb"
DPB_CORPO = {"prop": "lucidflex_50k", "strategie": [{"slug": "drift_pullback", "micro": 2.0}], "acquisto": "2026-10-26",
             "inizio": "2026-10-27", "fine": "2026-11-02", "esito": "fail", "costo_usd": 80.5, "attivazione_usd": 0.0,
             "trade": 15, "vinti": 6, "pnl_lordo_usd": -1841.5, "pnl_netto_usd": -1871.0, "payout_usd": 0.0,
             "nota": "BREACHED sulla dashboard: MLL toccato il 02/11 alle 10:11:11 CT"}
DPB_FILE = {"dashboard_breached.png": b"\x89PNG breached", "dashboard_dettaglio.png": b"\x89PNG dettaglio",
            "logs.csv": b"log\n", "note.md": b"# note\n", "ordini.csv": b"ordini\n",
            "report_grafico_2026-10-26_2026-11-03.xlsx": b"PK report"}


def apri_dpb(conn):
    """Il conto DPB come lo aveva importato lab.conti da multicharts/live."""
    pe = impostazioni.ultima(conn, "prop_eval")
    corpo = DPB_CORPO | {"book_versione": None, "prop_eval_versione": pe["versione"]}
    conti.apri(conn, DPB, "prop", corpo, "il conto DPB dell'archivio", "mario")
    for nome, dati in DPB_FILE.items():
        conti.carica_file(conn, DPB, nome, dati, "mario")


@pytest.fixture
def lab(conn):
    semina(conn, TRADING_LAB)
    storico.importa(conn, storico.piano([v for v in storico.MANIFESTO if v.slug in ("drift_pullback", "overnight_bias_orb")]))
    return conn


def test_il_conto_dpb(lab):
    apri_dpb(lab)
    c = conti.leggi(lab, DPB)
    corpo = c["versione"]["corpo"]
    assert c["destinazione"] == "prop" and corpo["prop"] == "lucidflex_50k" and corpo["esito"] == "fail"
    assert corpo["strategie"] == [{"slug": "drift_pullback", "micro": 2.0}] and corpo["book_versione"] is None
    assert (corpo["costo_usd"], corpo["pnl_netto_usd"], corpo["trade"], corpo["vinti"]) == (80.5, -1871.0, 15, 6)
    assert corpo["inizio"] == "2026-10-27" and corpo["fine"] == "2026-11-02" and corpo["prop_eval_versione"] == 1
    tipi = sorted(f["tipo"] for f in c["file"])
    assert tipi == ["dashboard", "dashboard", "log", "note", "ordini", "report"]
    nome, dati = conti.file(lab, DPB, c["file"][0]["id"])
    assert dati == DPB_FILE[nome]
    t = conti.elenco(lab, "prop")["totali"]
    assert (t["conti"], t["decisi"], t["passati"], t["pass_rate"]) == (1, 1, 0, 0.0)
    assert (t["guadagno_usd"], t["pnl_netto_usd"], t["aperti"]) == (-80.5, -1871.0, 0)
    assert conti.elenco(lab, "live")["conti"] == []
    assert catena.verifica(lab, "conti")["ok"] and catena.verifica(lab, "conti")["voci"] == 7


def test_apri_aggiorna_e_le_regole(lab):
    corpo = {"prop": "lucidflex_50k", "strategie": [{"slug": "drift_pullback", "micro": 1}], "costo_usd": 80.5,
             "book_versione": None}
    with pytest.raises(Rifiutata, match="nessuna"):
        conti.apri(lab, "x1", "prop", corpo | {"prop": "nessuna"}, "apro", "mario")
    with pytest.raises(Rifiutata, match="esito"):
        conti.apri(lab, "x1", "prop", corpo | {"esito": "boh"}, "apro", "mario")
    with pytest.raises(Rifiutata, match="non è una versione"):
        conti.apri(lab, "x1", "prop", corpo | {"strategie": [{"slug": "nessuna", "micro": 1}]}, "apro", "mario")
    with pytest.raises(Rifiutata, match="live non ha una prop"):
        conti.apri(lab, "x1", "live", corpo, "apro", "mario")
    with pytest.raises(Rifiutata, match="id"):
        conti.apri(lab, "X 1", "prop", corpo, "apro", "mario")
    with pytest.raises(Rifiutata, match="fine prima"):
        conti.apri(lab, "x1", "prop", corpo | {"inizio": "2026-12-03", "fine": "2026-12-01"}, "apro", "mario")
    c = conti.apri(lab, "x1", "prop", corpo | {"inizio": "2026-12-03"}, "apro l'eval", "mario")
    assert c["versione"]["n"] == 1 and c["versione"]["corpo"]["esito"] == "aperto"
    with pytest.raises(Doppione):
        conti.apri(lab, "x1", "prop", corpo, "di nuovo", "mario")
    nuovo = c["versione"]["corpo"] | {"esito": "pass", "fine": "2026-12-20", "pnl_netto_usd": 3100.0}
    with pytest.raises(Doppione, match="v1"):
        conti.aggiorna(lab, "x1", nuovo, "passata", "mario", 0)
    with pytest.raises(Doppione, match="uguale"):
        conti.aggiorna(lab, "x1", c["versione"]["corpo"], "niente", "mario", 1)
    c = conti.aggiorna(lab, "x1", nuovo, "passata", "mario", 1)
    assert [v["corpo"]["esito"] for v in c["versioni"]] == ["aperto", "pass"]
    funded = c["versione"]["corpo"] | {"esito": "funded chiuso", "payout_usd": 1500.0, "attivazione_usd": 0}
    conti.aggiorna(lab, "x1", funded, "il funded è morto dopo un payout", "mario", 2)
    conti.apri(lab, "v1", "live", {"broker": "AMP", "strategie": [{"slug": "overnight_bias_orb", "micro": 1}]},
               "conto live", "mario")
    t = conti.elenco(lab)["totali"]
    assert (t["conti"], t["decisi"], t["passati"], t["pass_rate"], t["aperti"]) == (2, 1, 1, 100.0, 1)
    assert t["guadagno_usd"] == 1500.0 - 80.5
    f = conti.carica_file(lab, "x1", "/qualcosa/dashboard_fine.png", b"\x89PNG...", "mario")
    assert f["tipo"] == "dashboard" and f["nome"] == "dashboard_fine.png"
    with pytest.raises(Doppione):
        conti.carica_file(lab, "x1", "altro.png", b"\x89PNG...", "mario")
    with pytest.raises(NonTrovata):
        conti.leggi(lab, "nessuno")
    assert catena.verifica(lab, "conti")["ok"]


def test_api(lab, db_url, monkeypatch):
    for k, v in (("DATABASE_URL", db_url), ("LAB_TOKEN_MARIO", M), ("LAB_TOKEN_AGENTE", A), ("LAB_WORKER", "0")):
        monkeypatch.setenv(k, v)
    from lab.api import app
    hm, ha = {"Authorization": f"Bearer {M}"}, {"Authorization": f"Bearer {A}"}
    apri_dpb(lab)
    with TestClient(app) as c:
        assert c.get("/api/conti", headers=ha).status_code == 403
        assert c.get("/api/eventi?catena=conti", headers=ha).status_code == 403
        r = c.get("/api/conti?destinazione=prop", headers=hm).json()
        assert [x["id"] for x in r["conti"]] == [DPB] and r["totali"]["guadagno_usd"] == -80.5
        d = c.get(f"/api/conti/{DPB}", headers=hm).json()
        png = next(f for f in d["file"] if f["nome"].endswith(".png"))
        f = c.get(f"/api/conti/{DPB}/file/{png['id']}", headers=hm)
        assert f.status_code == 200 and f.headers["content-type"] == "image/png" and f.content[:4] == b"\x89PNG"
        r = c.post("/api/conti", headers=hm, json={"id": "x2", "destinazione": "prop", "nota": "apro",
                                                    "corpo": {"prop": "lucidflex_50k", "strategie": [{"slug": "drift_pullback", "micro": 1}]}})
        assert r.status_code == 201
        r = c.post("/api/conti/x2", headers=hm, json={"corpo": r.json()["versione"]["corpo"] | {"esito": "fail"},
                                                       "nota": "MLL", "base_n": 1})
        assert r.status_code == 201 and r.json()["versione"]["n"] == 2
        r = c.post("/api/conti/x2/file?nome=note.md", headers=hm, content=b"# note")
        assert r.status_code == 201 and r.json()["tipo"] == "note"
        assert c.post("/api/conti/x2/file?nome=note.md", headers=ha, content=b"# x").status_code == 403
