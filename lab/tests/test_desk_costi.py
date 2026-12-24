"""I due comandi del desk di /ricerca (24/12/2026): `costi` (quello che riceve il critico) e `run-elenco`
(la meccanica si legge, non si rilancia)."""
import json
import shutil
import subprocess
from types import SimpleNamespace as NS

import pytest

import asset
from lab import cliente, slippage
from lab.schemi import Perimetro
from lab.tests.test_cliente import lab, lab_url                    # noqa: F401 - fixture
from lab.tests.test_run import MOTORE, STRATEGIA

ASSET = ["ES", "NQ", "CL", "GC", "BTCUSDT"]
# valori di prova, diversi tra loro: ES a zero tick (vale zero), GC senza il suo (vale quello di `costi`)
PERIMETRO = {"costi": {"slippage_tick_per_lato": 3.0},
             "mercati": {"ES": {"slippage_tick_per_lato": 0.0}, "NQ": {"slippage_tick_per_lato": 1.0},
                         "CL": {"slippage_tick_per_lato": 2.0}, "GC": {}, "BTCUSDT": {"slippage_tick_per_lato": 10.0}}}
BASE = {"comm_rt": {"MES": 1.1, "MCL": 1.2, "MGC": 1.3, "BTCUSDT": 1.5}, "comm_micro_rt": 0.9,
        "slippage_incluso": False}
TICK_PER_LATO = {"ES": 0.0, "NQ": 1.0, "CL": 2.0, "GC": 3.0, "BTCUSDT": 10.0}
COMM_MICRO = {"ES": 1.1, "NQ": 0.9, "CL": 1.2, "GC": 1.3}


@pytest.mark.parametrize("sim", ["ES", "NQ", "CL", "GC"])
def test_intero_e_micro_contro_slippage(sim):
    c = cliente._costi_mercato(sim, PERIMETRO, BASE)
    punto, ticks = asset.SCHEDE[sim]["punto"], TICK_PER_LATO[sim]
    comm = 2 * slippage.COMMISSIONE_IDEE_NUOVE_LATO[sim]
    slip = slippage.per_trade(ticks, slippage.TICK[sim], punto)
    assert c["intero"] == pytest.approx({"commissione": comm, "slippage": slip, "totale": comm + slip})
    slip_micro = slippage.per_trade(ticks, slippage.TICK[sim], punto / 10)
    assert c["micro"] == pytest.approx({"commissione": COMM_MICRO[sim], "slippage": slip_micro,
                                        "totale": COMM_MICRO[sim] + slip_micro})
    assert c["tick_per_lato"] == ticks


def test_i_tick_sono_quelli_di_perimetro_slippage():
    """Il client è solo libreria standard e rifà Perimetro.slippage: qui devono restare uguali."""
    per = NS(costi=NS(**PERIMETRO["costi"]),
             mercati={k: NS(slippage_tick_per_lato=v.get("slippage_tick_per_lato"))
                      for k, v in PERIMETRO["mercati"].items()})
    for sim in ASSET:
        assert cliente._costi_mercato(sim, PERIMETRO, BASE)["tick_per_lato"] == Perimetro.slippage(per, sim)


def test_btcusdt_in_percentuale_e_senza_micro():
    c = cliente._costi_mercato("BTCUSDT", PERIMETRO, BASE)
    assert c["micro"] is None and c["nome_micro"] is None               # l'1,50 di comm_rt non è un micro Lucid
    assert c["intero"]["commissione_pct"] == 2 * slippage.COMMISSIONE_IDEE_NUOVE_PCT["BTCUSDT"]
    assert c["intero"]["slippage"] == pytest.approx(slippage.per_trade(10, slippage.TICK["BTCUSDT"], 1.0))


def test_un_costo_che_manca_non_si_stima():
    senza_mes = {**BASE, "comm_rt": {}}
    es = cliente._costi_mercato("ES", PERIMETRO, senza_mes)
    assert es["micro"] is None and es["intero"] is not None              # niente ripiego sul costo di MNQ
    assert cliente._costi_mercato("NQ", PERIMETRO, senza_mes)["micro"] is not None
    assert cliente._costi_mercato("ES", PERIMETRO, None)["micro"] is None
    ym = cliente._costi_mercato("YM", PERIMETRO, BASE)                   # mercato senza scheda
    assert ym["intero"] is None and ym["micro"] is None


def test_costi_dal_client(lab_url):
    rc, out, err = lab("costi")
    assert rc == 0, err
    assert [r.split()[0] for r in out.splitlines()[1:]] == ASSET and "micro Lucid: non c'è" in out
    rc, out, _ = lab("--json", "costi", "nq", "YM")
    d = json.loads(out)
    assert rc == 0 and [c["mercato"] for c in d["costi"]] == ["NQ", "YM"] and d["costi"][1]["intero"] is None
    assert "YM       intero non disponibile · micro non disponibile" in lab("costi", "YM")[1]


@pytest.mark.skipif(not shutil.which("python3"), reason="niente python3 di sistema")
def test_costi_col_python_di_sistema(lab_url):
    r = subprocess.run(["python3", cliente.__file__, "--ruolo", "mario", "costi"], capture_output=True, text=True)
    assert r.returncode == 0 and "micro MNQ $" in r.stdout, r.stderr


def test_run_elenco_dice_versione_giorno_e_trade(lab_url, tmp_path):
    assert lab("idea", "conta", "--titolo", "t", "--porta", "user", "--orizzonte", "intraday", "--mercato", "NQ")[0] == 0
    assert lab("documento", "conta", "ipotesi", "-", stdin="regola\n")[0] == 0
    rc, out, _ = lab("run-elenco", "conta", ruolo="agente")
    assert rc == 0 and "in vigore —" in out and "nessuna run" in out
    py = tmp_path / "conta.py"
    py.write_text(STRATEGIA)
    carica = ("codice", "conta", "python", str(py), "--ipotesi", "1", "--motore", json.dumps(MOTORE))
    assert lab(*carica, ruolo="agente")[0] == 0
    assert lab("run", "conta", "meccanica", "--attendi", ruolo="agente")[0] == 0
    assert lab("run", "conta", "meccanica", "--giorno", "2024-01-03", "--attendi", ruolo="agente")[0] == 0
    rc, out, err = lab("run-elenco", "conta")
    righe = out.splitlines()
    assert rc == 0 and "in vigore v1" in righe[0] and len(righe) == 3, err + out
    assert "meccanica codice v1" in righe[1] and "trade " in righe[1] and "solo il giorno" not in righe[1]
    assert "solo il giorno 2024-01-03" in righe[2] and "trade " not in righe[2]
    # il codice corretto è una versione nuova: nessuna run vale per lei finché non si rifà la meccanica
    py.write_text(STRATEGIA + "\n# corretto\n")
    assert lab(*carica, ruolo="agente")[0] == 0
    out = lab("run-elenco", "conta", ruolo="agente")[1]
    assert "in vigore v2" in out and "codice v2" not in out
