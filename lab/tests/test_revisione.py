"""Il pacchetto del revisore critico (`cliente.py revisione`) e il suo blocco delle letture."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

from lab import cliente, ingressi, run
from lab.semina import TRADING_LAB
from lab.tests.test_cliente import lab, lab_url  # noqa: F401  (fixture)
from lab.tests.test_run import STRATEGIA

HOOK = TRADING_LAB / ".claude" / "hooks" / "revisore_letture.py"


def test_il_pacchetto_del_revisore(lab_url, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(cliente, "REVISIONE_DIR", tmp_path / "rev")
    monkeypatch.setattr(run, "_is_valido", lambda *a: None)
    spec, py = tmp_path / "SPEC.md", tmp_path / "s.py"
    spec.write_text("REGOLA: long alle 9:30, fuori alle 14.\n")
    py.write_text(STRATEGIA)
    motore = json.dumps(dict(classe="Prova", simbolo="NQ", tf=[5], punto=20.0, comm_lato=7.5, riscaldamento=1))
    assert lab("idea", "prova_rev", "--titolo", "t", "--porta", "user", "--orizzonte", "intraday", "--mercato", "NQ")[0] == 0
    lab("documento", "prova_rev", "spec", str(spec), ruolo="agente")
    lab("blocca", "prova_rev", ruolo="agente")
    rc, _, err = lab("codice", "prova_rev", "python", str(py), "--spec", "1", "--motore", motore, ruolo="agente")
    assert rc == 0, err
    for tipo in ("meccanica", "is", "ritardo"):
        rc, out, err = lab("run", "prova_rev", tipo, "--attendi")
        assert rc == 0 and "fatta" in out, out + err
    lab("annota", "prova_rev", "OPINIONE-DEL-DESK: per me è ottima")

    assert lab("revisione", "prova_rev", ruolo="agente")[0] == 1          # l'agente non vede i numeri
    rc, out, err = lab("revisione", "prova_rev", ruolo="giudice")
    assert rc == 0, err
    cart = tmp_path / "rev" / "prova_rev"
    assert {f.name for f in cart.iterdir()} == {
        "SPEC.md", "codice_python.py", "motore.json", "run_meccanica.txt", "run_is.txt", "robustezza_e_ritardo.txt",
        "is_report.txt", "is_trade.csv", "costi_e_finestre.txt", "run_ritardo.txt"}
    tutto = "".join(f.read_text() for f in cart.iterdir())
    assert "OPINIONE" not in tutto and "verdett" not in tutto.lower()
    assert (cart / "codice_python.py").read_text() == STRATEGIA
    assert "una barra dopo" in (cart / "run_ritardo.txt").read_text()
    righe = (cart / "is_trade.csv").read_text().splitlines()
    assert len(righe) == 23 and all(x.split(",")[3].startswith("2024-") for x in righe[1:])
    assert "ATTENZIONE" not in (cart / "is_report.txt").read_text()
    assert "troncamento: PASSA" in (cart / "run_meccanica.txt").read_text()
    # con l'IS di riferimento (dopo il verdetto) c'è la robustezza, con il ritardo in fondo e fuori dal conto
    rid = json.loads(lab("--json", "run-elenco", "prova_rev")[1])[1]["report_ids"][0]
    monkeypatch.setattr(ingressi, "_oos_e_is", lambda c, slug: (None, rid))
    rc, out, err = lab("robustezza", "prova_rev")
    assert rc == 0 and "ritardo di una barra (informativo, fuori dal conto)" in out and "resta" in out, out + err
    assert "su 6 passati" in out or "nessun esito" in out
    assert lab("revisione", "prova_rev")[0] == 0
    assert "una barra dopo" in (cart / "robustezza_e_ritardo.txt").read_text()
    assert "ATTENZIONE" not in (cart / "is_report.txt").read_text()
    assert lab("revisione", "prova_rev", "--togli")[0] == 0 and not cart.exists()


def _hook(tool, inp):
    ev = {"tool_name": tool, "tool_input": inp, "cwd": str(TRADING_LAB)}
    return subprocess.run([sys.executable, str(HOOK)], input=json.dumps(ev), text=True, capture_output=True).returncode


@pytest.mark.skipif(not HOOK.exists(), reason="senza .claude")
def test_il_revisore_legge_solo_il_pacchetto_e_il_motore():
    si = [("Read", {"file_path": ".lab-revisione/x/SPEC.md"}), ("Read", {"file_path": "backtest-engine/motore.py"}),
          ("Grep", {"pattern": "a", "path": ".lab-revisione/x"}), ("Glob", {"pattern": "*", "path": ".lab-revisione/x"})]
    no = [("Read", {"file_path": ".lab-revisione/../altro"}), ("Read", {"file_path": "research-engine/idee/x/SPEC.md"}),
          ("Read", {"file_path": "multicharts/strategies/DriftPullback/verdicts/a.md"}),
          ("Read", {"file_path": "backtest-engine/lab/semi/pipeline_status.json"}),
          ("Read", {"file_path": str(Path.home() / ".claude/projects/x/memory/MEMORY.md")}),
          ("Grep", {"pattern": "OOS"}), ("Glob", {"pattern": "**/*"}), ("Write", {"file_path": ".lab-revisione/x/a"}),
          ("Glob", {"pattern": "../*", "path": ".lab-revisione"})]
    assert [_hook(*x) for x in si] == [0] * len(si)
    assert [_hook(*x) for x in no] == [2] * len(no)


def test_controllo_negativo_sui_trade_della_misura(lab_url, tmp_path):  # noqa: F811
    """Ipotesi d'esempio: flussi di fine mese. Controllo dichiarato: dall'8 al 20 del mese non devono esserci."""
    py = tmp_path / "s.py"
    py.write_text(STRATEGIA)
    motore = json.dumps(dict(classe="Prova", simbolo="NQ", tf=[5], punto=20.0, comm_lato=1.75, riscaldamento=1))
    lab("idea", "fine_mese", "--titolo", "t", "--porta", "user", "--orizzonte", "intraday", "--mercato", "NQ")
    lab("documento", "fine_mese", "ipotesi", "-", ruolo="agente", stdin="## 8. Controllo negativo\ngiorni 8-20\n")
    lab("codice", "fine_mese", "python", str(py), "--ipotesi", "1", "--motore", motore, ruolo="agente")
    assert lab("run", "fine_mese", "meccanica", "--attendi", ruolo="agente")[0] == 0
    rc, out, err = lab("run", "fine_mese", "misura", "--attendi")
    assert rc == 0, err
    rid = out.split()[1]
    date = tmp_path / "date.txt"
    date.write_text("\n".join(f"2024-01-{g:02d}" for g in range(8, 21)))
    prima = lab("run-elenco", "fine_mese")[1]
    rc, out, err = lab("--json", "controllo", rid, "--date", str(date))
    assert rc == 0, err
    r = json.loads(out)
    assert r["controllo"]["trade"] == 10 and r["resto"]["trade"] == 12
    tutto = json.loads(lab("--json", "run-leggi", rid)[1])["metriche"]["curva"]
    assert r["controllo"]["netto"] + r["resto"]["netto"] == pytest.approx(sum(v for _, v in tutto), abs=0.05)
    assert lab("run-elenco", "fine_mese")[1] == prima                    # nessuna run in più
    assert "controllo negativo su fine_mese" in lab("controllo", rid, "--giorni", "lun", "--uscita", "1400-1410")[1]
    assert lab("controllo", rid)[0] == 1                                  # senza il filtro dichiarato, niente
    assert lab("controllo", rid, "--giorni", "lunedi")[0] == 1
    assert lab("controllo", rid, "--anni", "2024", ruolo="agente")[0] == 1    # l'agente non vede i numeri
    print(lab("controllo", rid, "--date", str(date))[1])
