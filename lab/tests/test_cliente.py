"""Il client delle skill (lab/cliente.py) contro un Lab vero, in un thread: il flusso di /ricerca e i ruoli."""
import contextlib
import io
import json
import re
import shutil
import socket
import subprocess
import threading
import time
import urllib.request

import pytest

from lab import cliente
from lab.semina import TRADING_LAB, semina
from lab.tests.test_run import STRATEGIA, scrivi_csv

TOK = {"mario": "m" * 40, "agente": "a" * 40, "giudice": "g" * 40}


@pytest.fixture
def lab_url(db_url, tmp_path, monkeypatch):
    from lab import db
    with db.connetti(db_url) as c:
        db.migra(c)
        semina(c)
    scrivi_csv(tmp_path / "dati" / "multicharts" / "NQ_1min.csv")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        porta = s.getsockname()[1]
    for k, v in {"HOST": "127.0.0.1", "PORT": str(porta), "DATABASE_URL": db_url, "LAB_WORKER": "1",
                 "LAB_DATI": str(tmp_path / "dati"), "LAB_URL": f"http://127.0.0.1:{porta}",
                 **{f"LAB_TOKEN_{r.upper()}": t for r, t in TOK.items()}}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("DATALAKE_URL", raising=False)
    from lab import avvia
    threading.Thread(target=avvia.main, daemon=True).start()
    for _ in range(100):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{porta}/health", timeout=1)
            break
        except OSError:
            time.sleep(0.1)
    return f"http://127.0.0.1:{porta}"


def lab(*argv, ruolo="mario", stdin=None):
    out, err = io.StringIO(), io.StringIO()
    vecchio = cliente.sys.stdin
    if stdin is not None:
        cliente.sys.stdin = io.StringIO(stdin)
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = cliente.main(["--ruolo", ruolo, *argv])
    finally:
        cliente.sys.stdin = vecchio
    return rc, out.getvalue(), err.getvalue()


def test_il_flusso_di_ricerca_dal_client(lab_url, tmp_path):
    rc, out, _ = lab("idea", "fine_mese", "--titolo", "Flussi di fine mese", "--porta", "user",
                     "--orizzonte", "intraday", "--mercato", "NQ")
    assert rc == 0 and "idea fine_mese registrata" in out and "perimetro v1" in out
    assert "fine_mese" in lab("stato", "--idee")[1] and "fine_mese" not in lab("stato")[1]
    rc, _, err = lab("idea", "oro", "--titolo", "t", "--porta", "user", "--orizzonte", "intraday", "--mercato", "GC")
    assert rc == 1 and "mancano i dati" in err
    ipotesi = tmp_path / "hypothesis.md"
    ipotesi.write_text("## Regola eseguibile\nlong alle 9:30, fuori alle 14\n")
    assert "ipotesi v1" in lab("documento", "fine_mese", "ipotesi", str(ipotesi), ruolo="agente")[1]
    assert "critica v1" in lab("documento", "fine_mese", "critica", "-", ruolo="agente", stdin="VERDETTO: GO\n")[1]

    # il coder carica la strategia legata all'ipotesi e guarda solo la meccanica
    py = tmp_path / "fine_mese.py"
    py.write_text(STRATEGIA)
    motore = json.dumps(dict(classe="Prova", simbolo="NQ", tf=[5], punto=20.0, comm_lato=7.5, riscaldamento=1))
    rc, out, err = lab("codice", "fine_mese", "python", str(py), "--ipotesi", "1", "--motore", motore, ruolo="agente")
    assert rc == 0 and "legato a ipotesi v1" in out, err
    rc, out, err = lab("run", "fine_mese", "meccanica", "--attendi", ruolo="agente")
    assert rc == 0 and "meccanica di fine_mese: fatta" in out, err + out
    assert "giorni_con_trade" in out and "ingressi_orari_piu_frequenti" in out and "netto" not in out
    # il test di troncamento arriva all'agente con la meccanica, e solo con i campi che non dicono se guadagna
    assert "  troncamento: " in out
    rid_m = out.split()[1]
    prova = json.loads(lab("--json", "run-leggi", rid_m, ruolo="agente")[1])["metriche"]["troncamento"]
    assert prova["esito"] == "passa", prova
    assert set(prova) <= {"esito", "tagli", "date_tagli", "non_coincidono", "prima_differenza", "motivo"}
    rc, out, _ = lab("run", "fine_mese", "meccanica", "--giorno", "2024-01-03", "--attendi", ruolo="agente")
    assert rc == 0 and "P.L" in out and "troncamento" not in out

    # la misura: il desk (mario) vede i numeri, l'agente no
    rc, out, _ = lab("run", "fine_mese", "misura", "--attendi")
    assert rc == 0 and "errori_standard" in out
    rid = int(out.split()[1])
    assert "errori_standard" not in lab("run-leggi", str(rid), ruolo="agente")[1]

    assert lab("documento", "fine_mese", "dossier", "-", stdin="dossier con i numeri")[0] == 0
    rc, _, err = lab("leggi", "fine_mese", "dossier", ruolo="agente")
    assert rc == 1 and "403" in err
    assert "dossier con i numeri" in lab("leggi", "fine_mese", "dossier", ruolo="giudice")[1]

    # diario, ricerca, stato, uccisione
    assert "annotato (fine_mese" in lab("annota", "fine_mese", "**Misurata.** sotto soglia")[1]
    assert "annotato (log generale" in lab("annota", "-", "**Idea scartata: gap fade.** già morta")[1]
    rc, out, _ = lab("cerca", "fine", "mese", ruolo="agente")
    assert "fine_mese" in out and "dossier" not in out
    assert "fine_mese" in lab("cerca", "sotto", "soglia")[1]
    assert lab("uccidi", "fine_mese", "--passo", "user", "--motivo", "x", ruolo="agente")[0] == 1      # agente: solo critic
    assert "chiusa al passo measure" in lab("uccidi", "fine_mese", "--passo", "measure", "--motivo", "sotto soglia")[1]
    # misurata e uccisa prima di una SPEC: è un'idea, non una strategia
    assert "fine_mese" not in lab("stato", "--tutti")[1] and "fine_mese" not in lab("stato", "--idee")[1]
    assert "fine_mese" in lab("stato", "--idee", "--tutti")[1]
    assert "registro" in lab("verifica")[1] and "ROTTA" not in lab("verifica")[1]


def test_dalla_spec_al_codice_easylanguage(lab_url, tmp_path):
    lab("idea", "obo_cli", "--titolo", "OBO", "--porta", "user", "--orizzonte", "intraday", "--mercato", "NQ")
    assert "obo_cli" in lab("stato", "--idee")[1]                 # senza SPEC: un'idea
    spec = tmp_path / "SPEC.md"
    spec.write_text("# SPEC\n## Pre-registrazione\n- via: B\n- k-varianti: 2\n")
    lab("documento", "obo_cli", "spec", str(spec), ruolo="agente")
    rc, out, _ = lab("blocca", "obo_cli", ruolo="agente")
    assert rc == 0 and "famiglia obo_cli: varianti IS già girate 0, con questa 1" in out
    assert "ATTENZIONE: la riga 'via:' non conta più" in out                 # la costruzione non ha soglie di edge
    el = tmp_path / "ObCli.txt"
    assert "obo_cli" in lab("stato")[1] and "obo_cli" not in lab("stato", "--idee")[1]      # con la SPEC: strategia
    el.write_text("Inputs: x(1);\n")
    assert "easylanguage v1" in lab("codice", "obo_cli", "easylanguage", str(el), "--spec", "1", ruolo="agente")[1]
    dove = tmp_path / "esportato.txt"
    lab("esporta", "obo_cli", "--a", str(dove))
    assert dove.read_text() == "Inputs: x(1);\n"
    rc, _, err = lab("giudica", "obo_cli", "s1", "1", ruolo="agente")
    assert rc == 1 and "403" in err


def test_motore_dal_registro_senza_importarlo():
    if not (cliente.ENGINE / "strategie" / "__init__.py").exists():
        pytest.skip("backtest-engine/strategie non c'è")
    m, f = cliente.motore_da_registro("gar")
    assert m == {"classe": "GAR", "simbolo": "GC", "tf": [15], "punto": 100.0, "comm_lato": 12.5, "riscaldamento": 5,
                 "tick": 0.1, "ore": 1} and f.name == "gar.py"
    with pytest.raises(cliente.Errore, match="non è in"):
        cliente.motore_da_registro("inesistente")


def test_senza_token_o_senza_lab(monkeypatch):
    monkeypatch.delenv("LAB_TOKEN_AGENTE", raising=False)
    assert "manca LAB_TOKEN_AGENTE" in lab("stato", ruolo="agente")[2]
    monkeypatch.setenv("LAB_TOKEN_MARIO", "x" * 40)
    monkeypatch.setenv("LAB_URL", "http://127.0.0.1:9")
    assert "il Lab non risponde" in lab("stato")[2]


@pytest.mark.skipif(not shutil.which("python3"), reason="niente python3 di sistema")
def test_gira_col_python_di_sistema():
    """Le skill lo lanciano con il python3 del Mac (3.9): niente sintassi più nuova."""
    r = subprocess.run(["python3", str(cliente.Path(cliente.__file__)), "--help"], capture_output=True, text=True)
    assert r.returncode == 0 and "stato" in r.stdout, r.stderr


def test_il_ruolo_e_obbligatorio():
    with pytest.raises(SystemExit) as e, contextlib.redirect_stderr(io.StringIO()):
        cliente.main(["stato"])
    assert e.value.code != 0


def test_il_giudice_dal_client(lab_url, tmp_path):
    """Quello che lanciano lab-judge e il desk di /lab: report, giudica s1 con le opzioni, verbale, giudizi."""
    from lab import archivio
    from lab.tests.test_verdetti import OBO, ridata
    s1, x10 = OBO / "reports" / "OBO_S1_100gg.xlsx", OBO / "reports" / "OBO_S1_100gg_x10.xlsx"
    if not archivio.disponibile() or not archivio.esiste(s1):
        pytest.skip("servono i report di multicharts (sul disco o nel Lab)")
    s1, x10 = archivio.su_disco(s1, tmp_path), archivio.su_disco(x10, tmp_path)
    lab("idea", "obo_g", "--titolo", "OBO", "--porta", "user", "--orizzonte", "intraday", "--mercato", "NQ")
    lab("documento", "obo_g", "spec", str(OBO / "SPEC.md"), ruolo="agente")
    lab("blocca", "obo_g", ruolo="agente")
    import tempfile
    from pathlib import Path
    with tempfile.TemporaryDirectory() as tmp:
        ids = []
        for f in (s1, x10):
            p = Path(tmp) / f.name
            p.write_bytes(ridata(f))
            rc, out, err = lab("report", "obo_g", "s1", str(p), "--spec", "1")
            assert rc == 0 and "33 trade" in out, err
            ids.append(out.split("#")[1].split()[0])
        rc, _, err = lab("report", "obo_g", "s1", str(p), "--spec", "1", ruolo="giudice")
        assert rc == 1 and "403" in err                                       # il giudice non carica
    rc, out, err = lab("giudica", "obo_g", "s1", ids[0], "--x10", ids[1], "--entrata", "0900-1215",
                       "--max-giorno", "4", "--flat", ruolo="giudice")
    assert rc == 0, err
    assert "OK   scaling x10" in out and "esito dello script passa" in out and "Ora: verbale" in out
    gid = out.split("GIUDIZIO ")[1].split()[0]
    rc, out, _ = lab("verbale", gid, "--nota", "**Passa.** preliminari come da checklist", ruolo="giudice")
    assert rc == 0 and "passa" in out
    assert "verbale" not in lab("verbale", gid, "--nota", "di nuovo", ruolo="giudice")[1]   # già verbalizzato
    assert "s1   script passa · passa" in lab("giudizi", "obo_g", ruolo="giudice")[1]
    rc, out, _ = lab("mostra", "obo_g", ruolo="agente")
    assert "verdetti {'s1': 'passa'}" in out and "report:" not in out
    assert "← rappresentativo" in lab("mostra", "obo_g")[1]
    assert '"idee_al_mese_max"' in lab("impostazione", "perimetro", ruolo="agente")[1]


def test_lo_storico_dal_client(lab_url, db_url):
    from lab import db, storico
    if not storico.PIPELINE.exists():
        pytest.skip("serve multicharts")
    with db.connetti(db_url) as c:
        storico.importa(c, storico.piano([v for v in storico.MANIFESTO if v.slug == "drift_pullback"]))
    rc, out, _ = lab("stato")
    assert rc == 0 and "drift_pullback" in out and "LIVE" not in out and "[storico lab.py]" in out
    assert "drift_pullback" not in lab("stato", "--catena", "registro")[1]
    out = lab("mostra", "drift_pullback")[1]
    assert "STORICO di lab.py ('DriftPullback'" in out and "8=run" in out
    assert "← rappresentativo" in out and "N 1439 · 3.09/g · PF 1.11 · WIN 64.5%" in out and "anni 2025:" in out
    assert "N 1439" not in lab("mostra", "drift_pullback", ruolo="agente")[1]
    out = lab("stato", ruolo="giudice")[1]
    riga = next(r for r in out.splitlines() if r.startswith("drift_pullback"))
    assert " 3499  2.68  1.12   64%  3.01" in riga and " 1439  1.11   64%  1.86" in riga
    rc, _, err = lab("documento", "drift_pullback", "nota", "-", stdin="x")
    assert rc == 1 and "storico di lab.py" in err


def test_il_simulatore_dal_client(lab_url, db_url):
    from lab import db, storico
    if not storico.PIPELINE.exists():
        pytest.skip("serve multicharts")
    with db.connetti(db_url) as c:
        storico.importa(c, storico.piano([v for v in storico.MANIFESTO
                                          if v.slug in ("drift_pullback", "overnight_bias_orb")]))
    rc, out, err = lab("simula", "--strat", "drift_pullback", "--strat", "overnight_bias_orb", "--micro", "2/1,1/1",
                       "--sim", "1000", "--dal", "2025-01-01", "--attendi", ruolo="giudice")
    assert rc == 0, err
    assert "SIMULAZIONE #1" in out and "· fatta" in out and "LucidFlex 50k" in out
    assert re.search(r"^  2/1\s+-?\d+", out, re.M) and "correlazione del P&L giornaliero: drift_pullback/overnight_bias_orb" in out
    assert "#1    fatta" in lab("simulazioni")[1]
    rc, _, err = lab("simula", "--strat", "drift_pullback", ruolo="agente")
    assert rc == 1 and "403" in err


def test_le_regole_dal_lab(lab_url):
    """Le regole in vigore le dice il Lab, a tutti i ruoli: versioni, costruzione, verifiche, prop."""
    rc, out, err = lab("regole", ruolo="agente")
    assert rc == 0, err
    assert "Versioni: pipeline v1, verifica_prop v1, verifica_live v1" in out
    assert "**Nessun verdetto manda al cimitero**" in out and "**1. Meccanica**" in out
    assert "IS con t ≥ 2.0, WR ≥ 55.0%" in out and "## I book delle prop" in out and "Δ pass rate iid ≥ +2.0 pp" in out
    assert "| `apex_50k_eod` |" in out


def test_le_destinazioni_dal_client(lab_url):
    """destinazione, prove, escludi: solo Mario; la prop non ha più stati né prove (17/12/2026), il live sì."""
    rc, out, err = lab("destinazione")
    assert rc == 0, err
    assert out.startswith("live:") and "la prova d'ingresso non si fa ancora" in out
    rc, _, err = lab("destinazione", "prop")
    assert rc == 1 and "non ci sono più prove" in err
    assert lab("prove")[1].strip() == "nessuna prova d'ingresso"
    rc, _, err = lab("destinazione", ruolo="agente")
    assert rc == 1 and "403" in err
    assert "Blocco morbido sul book" not in lab("regole")[1]
    rc, out, err = lab("book")
    assert rc == 0, err
    assert "lucidflex_50k" in out and "nessun book" in out


def test_conti_e_sentinella_dal_client(lab_url, db_url):
    import json as _json

    from lab import conti, db
    assert lab("idea", "fine_mese", "--titolo", "Flussi di fine mese", "--porta", "user", "--orizzonte", "intraday",
               "--mercato", "NQ")[0] == 0
    with db.connetti(db_url) as c:
        conti.apri(c, "e1", "prop", {"prop": "lucidflex_50k", "prop_eval_versione": 1, "account_id": "LTX1",
                                     "strategie": [{"slug": "fine_mese", "micro": 1}]}, "eval", "mario")
        for n, (tipo, d) in enumerate([("foto", {"account": "LTX1", "conto": "e1", "equity": 49700, "limite": 48000,
                                                 "distanza": 1700, "mll": 2000}),
                                       ("avviso", {"account": "LTX1", "conto": "e1", "livello": "attenzione",
                                                   "codice": "mll", "testo": "LucidFlex: mancano $900 al MLL"}),
                                       ("battito", {"mercato_aperto": True, "regole": "2026-12-02T10:00:00+00:00"})], 1):
            # un'ora fa, non una data fissa: "1 avviso" conta le ultime 24 ore
            c.execute("INSERT INTO sentinella_riga (file, riga, tipo, ts, account, conto, dati) VALUES "
                      "('2026-12-02/diario_20261202T15.jsonl', %s, %s, now() - interval '1 hour', %s, %s, %s)",
                      (n, tipo, d.get("account"), d.get("conto"), _json.dumps(d | {"tipo": tipo})))
    rc, out, _ = lab("conti")
    assert rc == 0 and "equity $49,700.00, MLL a $1,700.00 (limite $48,000.00), 1 avviso" in out
    rc, out, _ = lab("sentinella")
    assert rc == 0 and "non collegata" in out and "e1: equity $49,700.00" in out and "mancano $900" in out
    assert lab("sentinella", ruolo="agente")[0] != 0
