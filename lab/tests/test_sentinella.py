"""Il Lab e la sentinella (live-sentinel): le regole verso il VPS, il diario dal VPS, il dal vivo nei conti. La
prova di fondo usa la sentinella vera (../live-sentinel), con un file finto di MultiCharts."""
import datetime as dt
import json
import sys

import pytest

from lab import conti, sentinella, storico
from lab.semina import TRADING_LAB, semina

SENT = TRADING_LAB / "live-sentinel"
pytestmark = pytest.mark.skipif(not (TRADING_LAB / "multicharts" / "strategies").exists(),
                                reason="servono i report di multicharts/strategies")
EVAL = {"prop": "lucidflex_50k", "prop_eval_versione": 1, "account_id": "LTX123", "inizio": "2026-12-01",
        "strategie": [{"slug": "drift_pullback", "micro": 1}], "costo_usd": 80.5}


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


def test_le_regole_per_la_sentinella(lab, tmp_path):
    r = sentinella.regole(lab)
    assert r["avvisi"] == {"soglie": [0.5, 0.25], "soglia_fermo_s": 120}
    assert [(c["conto"], c["account"]) for c in r["conti"]] == [("e1", "LTX123"), ("l1", "AMP7")]
    e1 = r["conti"][0]
    assert e1["nome"].startswith("LucidFlex 50k") and (e1["conto_usd"], e1["mll"], e1["trailing"], e1["picco"]) == (50000, 2000, "eod", 50000)
    assert "mll" not in r["conti"][1]                                         # il live: solo i dati
    assert sentinella.scrivi_regole(lab, tmp_path) and not sentinella.scrivi_regole(lab, tmp_path)
    c = conti.leggi(lab, "e1")
    conti.aggiorna(lab, "e1", c["versione"]["corpo"] | {"picco_usd": 50800}, "il picco dalla dashboard", "mario", 1)
    assert sentinella.scrivi_regole(lab, tmp_path)
    assert json.loads((tmp_path / "dal_lab" / "regole.json").read_text())["conti"][0]["picco"] == 50800


def test_il_diario_si_importa_una_volta(lab, tmp_path):
    d = tmp_path / "verso_mac" / "2026-12-01"
    d.mkdir(parents=True)
    f = d / "diario_20261201T15.jsonl"
    righe = [{"tipo": "avvio", "ts": "2026-12-01T15:00:00+00:00"},
             {"tipo": "foto", "ts": "2026-12-01T15:00:05+00:00", "account": "LTX123", "conto": "e1", "equity": 49700,
              "limite": 48000, "distanza": 1700, "picco": 50000, "posizioni": []},
             {"tipo": "avviso", "ts": "2026-12-01T15:00:06+00:00", "account": "LTX123", "conto": "e1",
              "livello": "attenzione", "codice": "mll", "testo": "mancano"}]
    f.write_text("".join(json.dumps(x) + "\n" for x in righe) + '{"tipo": "battito"')
    assert sentinella.importa_diario(lab, tmp_path) == {"nuove": 3, "cattive": 0}
    assert sentinella.importa_diario(lab, tmp_path) == {"nuove": 0, "cattive": 0}
    f.write_text(f.read_text() + ', "ts": "2026-12-01T15:01:00+00:00", "conti": {}}\nnon json\n')
    assert sentinella.importa_diario(lab, tmp_path) == {"nuove": 2, "cattive": 1}
    v = conti.elenco(lab, "prop")["conti"]
    assert next(x for x in v if x["id"] == "e1")["dal_vivo"]["distanza"] == 1700
    s = sentinella.stato(lab)
    assert s["battito"]["ts"].startswith("2026-12-01T15:01") and s["avvisi"][0]["codice"] == "mll"
    assert sentinella.storia(lab, "e1")["foto"][0]["equity"] == 49700


@pytest.mark.skipif(not (SENT / "sentinella").exists(), reason="serve ../live-sentinel")
def test_dal_lab_alla_sentinella_e_ritorno(lab, tmp_path):
    sys.path.insert(0, str(SENT))
    try:
        from sentinella.motore import CT, UTC
        from sentinella.sentinella import Config, Sentinella
    finally:
        sys.path.remove(str(SENT))
    sentinella.scrivi_regole(lab, tmp_path)                                    # il Lab: dal_lab/regole.json
    cfg = Config(ingresso=tmp_path / "vps" / "ingresso", uscita=tmp_path / "verso_mac",
                 regole=tmp_path / "dal_lab" / "regole.json", stato=tmp_path / "vps" / "stato")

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
    assert sentinella.importa_diario(lab, tmp_path)["nuove"] >= 4              # avvio, regole, foto, avviso, battito
    vivo = sentinella.dal_vivo(lab)["e1"]
    assert (vivo["equity"], vivo["limite"], vivo["distanza"]) == (48900, 48000, 900)
    assert [a["codice"] for a in sentinella.stato(lab)["avvisi"]] == ["mll"]
