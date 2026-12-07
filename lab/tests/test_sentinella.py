"""Il Lab e la sentinella (live-sentinel) attraverso il bridge: le regole verso il VPS, il diario dal VPS, il dal vivo
nei conti, la spia. Il bridge è quello vero (../live-sentinel/bridge, servito da uvicorn su una porta locale), e la
prova di fondo usa la sentinella vera (../live-sentinel) con il suo trasporto e un file finto di MultiCharts."""
import datetime as dt
import importlib.util
import json
import os
import socket
import sys
import threading
import time
import urllib.request

import pytest

from lab import archivio
from lab import conti, sentinella, storico
from lab.semina import TRADING_LAB, semina

SENT = TRADING_LAB / "live-sentinel"
pytestmark = [pytest.mark.skipif(not archivio.disponibile(),
                                 reason="servono i report di multicharts/strategies (sul disco o nel Lab)"),
              pytest.mark.skipif(not (SENT / "bridge" / "bridge.py").exists(), reason="serve ../live-sentinel/bridge")]
EVAL = {"prop": "lucidflex_50k", "prop_eval_versione": 1, "account_id": "LTX123", "inizio": "2026-12-01",
        "strategie": [{"slug": "drift_pullback", "micro": 1}], "costo_usd": 80.5}
VPS, MAC = "v" * 40, "m" * 40


def _avvia_bridge(cartella):
    """Il bridge vero su una porta libera, con i dati in `cartella`. Ritorna (url, ferma)."""
    import uvicorn
    spec = importlib.util.spec_from_file_location("bridge_vero", SENT / "bridge" / "bridge.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["bridge_vero"] = mod                     # pydantic risolve i tipi dal modulo
    spec.loader.exec_module(mod)
    with socket.socket() as so:
        so.bind(("127.0.0.1", 0))
        porta = so.getsockname()[1]
    os.environ["BRIDGE_DATA"] = str(cartella)
    srv = uvicorn.Server(uvicorn.Config(mod.app, host="127.0.0.1", port=porta, log_level="warning"))
    t = threading.Thread(target=srv.run, daemon=True)
    t.start()
    url = f"http://127.0.0.1:{porta}"
    for _ in range(100):
        try:
            urllib.request.urlopen(url + "/health", timeout=1)
            break
        except OSError:
            time.sleep(0.05)

    def ferma():
        srv.should_exit = True
        t.join(timeout=5)
    return url, ferma


@pytest.fixture
def bridge(tmp_path, monkeypatch):
    """Il bridge vero; il Lab lo vede con il token del Mac. Ritorna l'url; `bridge.nuovo()` lo rifà da zero."""
    monkeypatch.setenv("BRIDGE_TOKEN_VPS", VPS)
    monkeypatch.setenv("BRIDGE_TOKEN_MAC", MAC)
    monkeypatch.setenv("BRIDGE_DATA", str(tmp_path / "railway"))
    url, ferma = _avvia_bridge(tmp_path / "railway")
    fermi = [ferma]
    monkeypatch.setenv("LAB_BRIDGE_URL", url)
    monkeypatch.setenv("LAB_BRIDGE_TOKEN", MAC)
    sentinella._ULTIMO.clear()

    class Url(str):
        def nuovo(self):
            """Il volume su Railway perso: un bridge vuoto, con un archivio nuovo."""
            fermi[0]()
            u, f = _avvia_bridge(tmp_path / "railway_rifatto")
            fermi[0] = f
            monkeypatch.setenv("LAB_BRIDGE_URL", u)
            return u
    yield Url(url)
    fermi[0]()


def manda(url, righe):
    """Il VPS manda righe del diario (come fa il trasporto della sentinella)."""
    req = urllib.request.Request(url + "/diario", data=json.dumps({"righe": righe}).encode(), method="POST",
                                 headers={"Authorization": f"Bearer {VPS}", "Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req).read())


@pytest.fixture
def lab(conn):
    semina(conn, TRADING_LAB)
    storico.importa(conn, storico.piano([v for v in storico.MANIFESTO if v.slug == "drift_pullback"]))
    conti.apri(conn, "e1", "prop", EVAL, "eval", "mario")
    conti.apri(conn, "e2", "prop", EVAL | {"account_id": None}, "senza numero", "mario")
    conti.apri(conn, "e3", "prop", EVAL | {"account_id": "LTX999", "esito": "fail"}, "chiuso", "mario")
    conti.apri(conn, "l1", "live", {"broker": "AMP", "account_id": "AMP7", "strategie": [{"slug": "drift_pullback",
                                                                                          "micro": 1}]}, "live", "mario")
    return conn


def test_le_regole_per_la_sentinella(lab, bridge):
    r = sentinella.regole(lab)
    assert r["avvisi"] == {"soglie": [0.5, 0.25], "soglia_fermo_s": 120}
    assert [(c["conto"], c["account"]) for c in r["conti"]] == [("e1", "LTX123"), ("l1", "AMP7")]
    e1 = r["conti"][0]
    assert e1["nome"].startswith("LucidFlex 50k") and (e1["conto_usd"], e1["mll"], e1["trailing"], e1["picco"]) == (50000, 2000, "eod", 50000)
    assert "mll" not in r["conti"][1]                                         # il live: solo i dati
    br = sentinella.Bridge()
    assert sentinella.manda_regole(lab, br) and not sentinella.manda_regole(lab, br)
    assert not sentinella.manda_regole(lab, sentinella.Bridge())             # un Lab ripartito: il bridge le ha già
    c = conti.leggi(lab, "e1")
    conti.aggiorna(lab, "e1", c["versione"]["corpo"] | {"picco_usd": 50800}, "il picco dalla dashboard", "mario", 1)
    assert sentinella.manda_regole(lab, br)
    assert br.json("/regole")["conti"][0]["picco"] == 50800


def test_il_diario_si_importa_una_volta(lab, bridge):
    f = "2026-12-01/diario_20261201T15.jsonl"
    righe = [{"tipo": "avvio", "ts": "2026-12-01T15:00:00+00:00"},
             {"tipo": "foto", "ts": "2026-12-01T15:00:05+00:00", "account": "LTX123", "conto": "e1", "equity": 49700,
              "limite": 48000, "distanza": 1700, "picco": 50000, "posizioni": []},
             {"tipo": "avviso", "ts": "2026-12-01T15:00:06+00:00", "account": "LTX123", "conto": "e1",
              "livello": "attenzione", "codice": "mll", "testo": "mancano"}]
    manda(bridge, [{"file": f, "riga": n, "testo": json.dumps(x)} for n, x in enumerate(righe, 1)])
    br = sentinella.Bridge()
    assert sentinella.importa(lab, br) == {"nuove": 3, "cattive": 0}
    assert sentinella.importa(lab, br) == {"nuove": 0, "cattive": 0}
    manda(bridge, [{"file": f, "riga": 3, "testo": "doppia"},                 # rimandata dopo un errore: niente
                   {"file": f, "riga": 4, "testo": '{"tipo": "battito", "ts": "2026-12-01T15:01:00+00:00", "conti": {}}'},
                   {"file": f, "riga": 5, "testo": "non json"}])
    assert sentinella.importa(lab, br) == {"nuove": 2, "cattive": 1}
    assert lab.execute("SELECT count(*), count(seq) FROM sentinella_riga").fetchone() == (5, 5)
    v = conti.elenco(lab, "prop")["conti"]
    assert next(x for x in v if x["id"] == "e1")["dal_vivo"]["distanza"] == 1700
    s = sentinella.stato(lab)
    assert s["configurata"] and s["battito"]["ts"].startswith("2026-12-01T15:01") and s["avvisi"][0]["codice"] == "mll"
    assert sentinella.storia(lab, "e1")["foto"][0]["equity"] == 49700


def test_il_bridge_rifatto(lab, bridge):
    """Il volume del bridge perso: il diario riparte da seq 1 con un archivio nuovo. Il Lab riprende da capo, non
    riscarica le righe che aveva già e ricarica le regole."""
    br = sentinella.Bridge()
    f = "2026-12-01/diario_20261201T15.jsonl"
    manda(bridge, [{"file": f, "riga": n, "testo": '{"tipo": "battito", "ts": "2026-12-01T15:0%d:00+00:00"}' % n}
                   for n in (1, 2, 3)])
    assert sentinella.sincronizza(lab, br) == {"regole_mandate": True, "nuove": 3, "cattive": 0}
    nuovo = bridge.nuovo()
    br.url = nuovo
    # la sentinella (con il suo stato perso) rimanda anche righe vecchie: quelle il Lab le ha già
    manda(nuovo, [{"file": f, "riga": n, "testo": '{"tipo": "battito", "ts": "2026-12-01T15:0%d:00+00:00"}' % n}
                  for n in (2, 3, 4)])
    assert sentinella.sincronizza(lab, br) == {"regole_mandate": True, "nuove": 1, "cattive": 0}
    assert br.json("/regole")["conti"]                                        # le regole sono di nuovo sul bridge
    assert sentinella.sincronizza(lab, br) == {"regole_mandate": False, "nuove": 0, "cattive": 0}
    cur = lab.execute("SELECT archivio, seq FROM sentinella_cursore ORDER BY aggiornato").fetchall()
    assert len(cur) == 2 and cur[-1] == (br.archivio, 3)                       # il cursore va avanti anche sui doppi


def test_la_spia(bridge, monkeypatch):
    b = sentinella.bridge_stato()
    assert b["configurato"] and b["problemi"] == ["dal VPS non è ancora arrivato niente"]
    manda(bridge, [{"file": "d.jsonl", "riga": 1, "testo": "{}"}])
    assert sentinella.bridge_stato()["problemi"] == []
    dopo = dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=10)
    assert "il VPS non manda righe" in sentinella.bridge_stato(dopo)["problemi"][0]
    monkeypatch.setenv("LAB_BRIDGE_URL", "http://127.0.0.1:9")
    assert "il bridge non risponde" in sentinella.bridge_stato()["problemi"][0]
    monkeypatch.delenv("LAB_BRIDGE_URL")
    assert sentinella.bridge_stato() == {"configurato": False, "problemi": [], "stato": None, "lab": None}


def test_globex():
    ct = lambda s: dt.datetime.fromisoformat(s).replace(tzinfo=sentinella.CT)
    assert sentinella.globex_aperto(ct("2026-12-07T10:00:00"))                    # lunedì
    assert not sentinella.globex_aperto(ct("2026-12-07T16:30:00"))                # la pausa
    assert not sentinella.globex_aperto(ct("2026-12-05T12:00:00"))                # sabato
    assert not sentinella.globex_aperto(ct("2026-12-06T16:00:00")) and sentinella.globex_aperto(ct("2026-12-06T17:00:00"))
    assert not sentinella.globex_aperto(ct("2026-12-04T16:00:00"))                # venerdì sera


def test_dal_lab_alla_sentinella_e_ritorno(lab, bridge, tmp_path):
    """Il giro intero: il Lab manda le regole al bridge, il trasporto della sentinella le porta sul VPS, la sentinella
    legge il connettore finto e scrive il diario, il trasporto lo manda al bridge, il Lab lo importa."""
    sys.path.insert(0, str(SENT))
    try:
        from sentinella.motore import CT, UTC
        from sentinella.sentinella import Config, Sentinella
        from sentinella.trasporto import Trasporto
    finally:
        sys.path.remove(str(SENT))
    br = sentinella.Bridge()
    assert sentinella.manda_regole(lab, br)                                    # Mac -> bridge
    vps = tmp_path / "vps"
    cfg = Config(ingresso=vps / "ingresso", uscita=vps / "uscita", regole=vps / "dal_lab" / "regole.json",
                 stato=vps / "stato")
    tr = Trasporto(bridge, VPS, cfg.uscita, cfg.regole, cfg.stato, log=lambda *a, **k: None)
    assert tr.regole_dal_lab()                                                 # bridge -> VPS

    class Muto:
        attivo = False

        def manda(self, e):
            return None
    s = Sentinella(cfg, Muto())
    f = cfg.ingresso / "mc" / "LTX123_20261201.jsonl"                           # il connettore MultiCharts, finto
    f.parent.mkdir(parents=True)
    f.write_text(json.dumps({"v": 1, "fonte": "mc", "account": "LTX123", "ts": "2026-12-01T09:00:05", "equity": 48900,
                             "pnl_aperto": -100, "posizioni": [{"simbolo": "MNQZ26", "qta": 1}]}) + "\n")
    s.giro(dt.datetime(2026, 12, 1, 9, 0, 10, tzinfo=CT).astimezone(UTC))
    assert tr.diario() >= 4                                                    # VPS -> bridge
    assert sentinella.importa(lab, br)["nuove"] >= 4                          # bridge -> Mac: avvio, regole, foto, avviso, battito
    vivo = sentinella.dal_vivo(lab)["e1"]
    assert (vivo["equity"], vivo["limite"], vivo["distanza"]) == (48900, 48000, 900)
    assert [a["codice"] for a in sentinella.stato(lab)["avvisi"]] == ["mll"]
    regole_viste = [json.loads(r[0]) for r in lab.execute(
        "SELECT dati::text FROM sentinella_riga WHERE tipo = 'regole'")]
    assert regole_viste and regole_viste[0]["conti"] == {"LTX123": "e1", "AMP7": "l1"}
