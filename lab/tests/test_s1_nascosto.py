"""Lo S1 nascosto a video (28/12/2026): con il ruolo mario il client non mostra netto, PF, t, win rate né i P&L dello
S1; il giudice li vede come prima e i dati del Lab non cambiano. In più la frase che il desk aspetta per il
bottone «lancia la meccanica»."""
import json
import re

import pytest

from lab import cliente, run
from lab.strategie import Rifiutata
from lab.tests import aiuti
from lab.tests.test_cliente import lab, lab_url                                    # noqa: F401 - fixture
from lab.tests.test_run import MOTORE, STRATEGIA, _spec, dati                      # noqa: F401 - fixture
from lab.tests.test_run import lab as lab_db                                       # noqa: F401 - fixture

# quello che non deve comparire: etichette e chiavi dei risultati
RISULTATI = re.compile(r"netto|\bNet\b|\bPF\b|\bWIN\b|\bWR\b|win rate|avg trade|punti:|R:R|max DD|\bDD chiusi|"
                       r'"(netto|pf|win|rr|t|media|max_dd|anni|peggiore|wr|dd|net|avg)":')


def test_il_client_nasconde_lo_s1(lab_url, tmp_path):
    lab("idea", "s1_cli", "--titolo", "S1", "--porta", "user", "--orizzonte", "intraday", "--mercato", "NQ")
    spec = tmp_path / "SPEC.md"
    spec.write_text("# SPEC\n## Pre-registrazione\n- attesa: x\n")
    lab("documento", "s1_cli", "spec", str(spec), ruolo="agente")
    lab("blocca", "s1_cli", ruolo="agente")
    py = tmp_path / "s1_cli.py"
    py.write_text(STRATEGIA)
    lab("codice", "s1_cli", "python", str(py), "--spec", "1", "--motore", json.dumps(MOTORE), ruolo="agente")
    rc, out, err = lab("run", "s1_cli", "meccanica", "--attendi")
    assert rc == 0 and "troncamento: PASSA" in out, err + out

    rc, out, err = lab("run", "s1_cli", "s1", "--attendi")
    assert rc == 0 and "report: #" in out and "S1 nascosti" in out, err + out     # gli id servono al judge
    assert not RISULTATI.search(out), out
    rid, x10 = re.findall(r"#(\d+)", out.split("report:")[1])
    run_id = out.split()[1]

    rc, out, err = lab("giudica", "s1_cli", "s1", rid, "--x10", x10, ruolo="giudice")
    assert rc == 0 and "MISURE" in out and "punti:" in out and "Net " in out, err  # il giudice vede tutto
    gid = re.search(r"GIUDIZIO (\d+)", out).group(1)
    assert lab("verbale", gid, "--nota", "netto $123 nel s1", ruolo="giudice")[0] == 0
    assert '"netto"' in lab("--json", "mostra", "s1_cli", ruolo="giudice")[1]

    for argv in (("mostra", "s1_cli"), ("--json", "mostra", "s1_cli"), ("run-leggi", run_id),
                 ("--json", "run-leggi", run_id), ("run-elenco", "s1_cli"), ("--json", "run-elenco", "s1_cli"),
                 ("giudizi", "s1_cli"), ("--json", "giudizi", "s1_cli"), ("stato",), ("--json", "stato")):
        rc, out, err = lab(*argv)
        assert rc == 0, err
        if argv == ("stato",):                                     # solo l'intestazione ha le colonne IS e OOS
            out = out.split("\n", 1)[1]
        assert not RISULTATI.search(out) and "netto $123" not in out, f"{argv}: {out}"
    g = json.loads(lab("--json", "giudizi", "s1_cli")[1])[0]
    assert "STAGE 1" in g["output"] and "trade al giorno" in g["output"] and set(g["metriche"]) == {"n"}
    assert g["verdetti"][0]["nota"].startswith("nota nascosta")


def test_replica_dello_s1():
    r = cliente.senza_s1({"fase": "s1", "esito": "ok", "quota": 1.0, "scarto": 0.01,
                          "testo": "REPLICA s1\n  trade MC 3, motore 3\n  punti netti MC 10, motore 11\n  ESITO: REPLICA OK"})
    assert r == {"fase": "s1", "esito": "ok", "testo": "REPLICA s1\n  trade MC 3, motore 3\n  ESITO: REPLICA OK"}
    is_ = {"fase": "is", "netto": 1.0, "nota": "n"}
    assert cliente.senza_s1(is_) == is_


def test_il_messaggio_della_meccanica_che_manca(lab_db):
    """Strategia.tsx mette il bottone «lancia la meccanica» solo su questa frase."""
    frase = re.compile(r"manca la meccanica intera del codice python v(\d+)")
    conn = lab_db
    _spec(conn)

    def rifiuto():
        with pytest.raises(Rifiutata) as e:
            run.chiedi(conn, "prova_run", "s1", "mario")
        return str(e.value)

    assert frase.search(rifiuto()).group(1) == "2"
    run.chiedi(conn, "prova_run", "meccanica", "mario")
    assert "in coda" in (m := rifiuto()) and not frase.search(m)
    run.esegui(conn, run.prendi(conn, "t"))
    aiuti.meccanica(conn, "prova_run", esito="non verificabile")
    assert "NON VERIFICABILE" in (m := rifiuto()) and not frase.search(m)
    aiuti.meccanica(conn, "prova_run", esito="fallisce")
    assert "FALLISCE" in (m := rifiuto()) and not frase.search(m)
