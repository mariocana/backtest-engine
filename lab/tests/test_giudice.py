"""Il giudice del Lab dà gli stessi verdetti di lab.py.

- Le copie in lab/giudici/ sono identiche a multicharts/docs.
- Le funzioni portate da lab.py danno lo stesso risultato delle originali.
- Test d'oro: ogni verdetto s1/is/oos scritto in multicharts/strategies/*/verdicts/ si rifà sullo stesso
  report e dà lo stesso esito dello script, con le stesse n, t e DD.
"""
import importlib.util
import re
import sys
from pathlib import Path

import pytest

from lab import giudice as g
from lab.schemi import PipelineProp
from lab.semina import SOGLIE_PROP, TRADING_LAB

MC = TRADING_LAB / "multicharts"
DOCS = MC / "docs"
PIPE = PipelineProp.model_validate(SOGLIE_PROP | {"stage": []})

richiede_mc = pytest.mark.skipif(not (DOCS / "lab.py").exists(), reason="serve multicharts accanto a backtest-engine")


@pytest.fixture(scope="module")
def lab_py():
    spec = importlib.util.spec_from_file_location("mc_lab_py", DOCS / "lab.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@richiede_mc
@pytest.mark.parametrize("f", g.FILE_GIUDICI)
def test_copie_identiche(f):
    assert (g.GIUDICI / f).read_bytes() == (DOCS / f).read_bytes(), \
        f"lab/giudici/{f} non è più uguale a multicharts/docs/{f}: ricopialo"


@richiede_mc
def test_leggi_spec_e_soglia_k_come_lab_py(lab_py, tmp_path):
    for testo in ("# x\nvia: B\nk-varianti: 3\n", "- via: A | B\n", "nulla\n", "## Pre-registrazione\n* via: a\n"):
        f = tmp_path / "SPEC.md"
        f.write_text(testo)
        mio, suo = g.leggi_spec(testo), lab_py.leggi_spec(str(f))
        assert (mio["via"], mio["k"], mio["blocco"]) == (suo["via"], suo["k"], suo["blocco"])
    for k in (1, 2, 5, 20, 50):
        assert g.soglia_k(k) == lab_py.soglia_k(k)


def _fm(path: Path) -> tuple[dict, str]:
    testo = path.read_text(encoding="utf8")
    m = re.match(r"^---\n(.*?)\n---\n", testo, re.S)
    return dict(r.split(":", 1) for r in m.group(1).splitlines() if ":" in r) | {}, testo


def _verdetti():
    out = []
    for f in sorted(MC.glob("strategies/*/verdicts/*_*.md")) if MC.exists() else []:
        m = re.fullmatch(r"(.+)_(s1|is|oos)\.md", f.name)
        if m:
            out.append(pytest.param(f, m.group(1), m.group(2), id=f"{f.parent.parent.name}-{f.name}"))
    return out


@richiede_mc
@pytest.mark.parametrize("vfile, stem, fase", _verdetti())
def test_d_oro_stesso_verdetto_di_lab_py(vfile, stem, fase):
    fm, testo = _fm(vfile)
    fm = {k.strip(): v.strip() for k, v in fm.items()}
    report = MC / fm["report"]
    spec = vfile.parent.parent / f"{stem}.md"
    if not report.exists() or not spec.exists():
        pytest.skip(f"manca {report.name if not report.exists() else spec.name}")
    opz = {}
    if fase == "s1":
        e = re.search(r"ingressi dentro (\d{4})-(\d{4})", testo)
        mg = re.search(r"trade al giorno: massimo \d+ \(SPEC: (\d+)\)", testo)
        x = re.search(r"scaling x10 \(([^)]+)\)", testo)
        opz = {"entrata": f"{e.group(1)}-{e.group(2)}" if e else None,
               "max_giorno": int(mg.group(1)) if mg else None,
               "flat": "flat la sera:" in testo,
               "x10": (MC / x.group(1)).read_bytes() if x and (MC / x.group(1)).exists() else None}
    k = re.search(r"edge zero con k = (\d+)", testo)
    is_v = vfile.with_name(f"{stem}_is.md")
    is_fm = {kk.strip(): vv.strip() for kk, vv in _fm(is_v)[0].items()} if is_v.exists() else {}
    dd_is = float(is_fm["dd"]) if fase == "oos" and is_fm.get("dd") else None
    r = g.giudica_report(fase, report.read_bytes(), spec.read_text(encoding="utf8"), PIPE,
                         k_famiglia=int(k.group(1)) if k else 1, dd_is=dd_is, via_is=is_fm.get("via"),
                         nome=report.name, **opz)
    assert r["esito_script"] == fm["esito_script"], r["output"][-1500:]
    assert r["via"] == fm["via"]
    if "n" in fm:
        assert r["metriche"]["n"] == int(fm["n"])
        assert round(r["metriche"]["t"], 2) == float(fm["t"])
        assert round(r["metriche"]["dd"]) == round(float(fm["dd"]))


@richiede_mc
def test_controlli_s1_come_lab_py(lab_py):
    rep = MC / "strategies/OvernightBiasORB/reports/OBO_S1_100gg.xlsx"
    x10 = MC / "strategies/OvernightBiasORB/reports/OBO_S1_100gg_x10.xlsx"
    if not rep.exists():
        pytest.skip("report S1 di OBO non presente")
    sys.path.insert(0, str(DOCS))
    try:
        suo = lab_py.controlli_s1(str(rep), str(x10), "0900-1215", 4, True)
    finally:
        sys.path.remove(str(DOCS))
    mio = g.controlli_s1(str(rep), str(x10), "0900-1215", 4, True, nome_x10=lab_py.rel(str(x10)))
    assert mio == suo


def test_gate_con_soglie_cambiate():
    m = {"t": 2.1, "wr": 56.0, "rr": 0.9, "dd": 1000.0}
    assert g.gate(m, PIPE.gate_is, "is")[1]
    piu_severa = PIPE.gate_is.model_copy(update={"t_min": 2.5})
    testo, ok = g.gate(m, piu_severa, "is")
    assert not ok and "NO   t >= 2,5" in testo


def test_regole_del_verbale():
    assert g.esito_verbale("is", "passa", [], None, None) == "passa"
    with pytest.raises(g.ErroreGiudizio, match="non si cambia"):
        g.esito_verbale("is", "non passa", [], "passa", "voglio")
    with pytest.raises(g.ErroreGiudizio, match="invalido"):
        g.esito_verbale("is", "passa", [["NO", "Commissione: 0"]], None, None)
    with pytest.raises(g.ErroreGiudizio, match="richiede una nota"):
        g.esito_verbale("oos", "passa", [], "invalido", "")
    assert g.esito_verbale("oos", "passa", [], "sospeso", "chiedo a Mario") == "sospeso"
    with pytest.raises(g.ErroreGiudizio, match="bug vale solo per s1"):
        g.esito_verbale("is", "passa", [], "bug", "x")
    with pytest.raises(g.ErroreGiudizio, match="i controlli dicono bug"):
        g.esito_verbale("s1", "bug", [], "passa", None)


# ---------------------------------------------------------------- book (fase 5b)

@richiede_mc
def test_ini_generato_si_legge_come_l_originale():
    from lab.semina import leggi_prop_eval
    ps = g._modulo("prop_sim")
    originale = ps.PROP_FILE
    ps.PROP_FILE = str(DOCS / "prop_firms.ini")
    vecchio = ps.leggi_prop()
    import tempfile
    with tempfile.NamedTemporaryFile("w", suffix=".ini", delete=False) as f:
        f.write(g.ini_da_prop_eval(leggi_prop_eval(DOCS / "prop_firms.ini")))
    ps.PROP_FILE = f.name
    try:
        assert ps.leggi_prop() == vecchio
    finally:
        ps.PROP_FILE = originale


def _book_verdetti():
    out = []
    for f in sorted(MC.glob("strategies/*/verdicts/*_book.md")) if MC.exists() else []:
        out.append(pytest.param(f, id=f"{f.parent.parent.name}-{f.name}"))
    return out


@richiede_mc
@pytest.mark.parametrize("vfile", _book_verdetti())
def test_d_oro_book_come_lab_py(vfile):
    from lab.semina import leggi_prop_eval
    testo = vfile.read_text(encoding="utf8")
    cmd = re.search(r"`gate_marginale.py docs/gate_marginale.py (.*?)`", testo).group(1).split()
    book, cand, dal = [], None, None
    it = iter(cmd)
    for k in it:
        v = next(it)
        if k in ("--book", "--cand"):
            p, m, *c = v.split(":")
            if not (MC / p).exists():
                pytest.skip(f"manca {p}")
        if k == "--book":
            book.append((p, (MC / p).read_bytes(), float(m), float(c[0]) if c else None, float(c[1]) if c else None))
        elif k == "--cand":
            cand = (p, (MC / p).read_bytes(), float(m))
        elif k == "--dal":
            dal = v
    r = g.giudica_book(cand, book, PIPE, leggi_prop_eval(DOCS / "prop_firms.ini"), dal=dal)
    d = re.search(r"differenza \(pp\)\s+([+-]?[\d.]+)\s+([+-]?[\d.]+)", testo)
    pegg = re.search(r"candidata: \$(-?[\d.]+)", testo)
    fm = dict(x.split(":", 1) for x in re.match(r"^---\n(.*?)\n---", testo, re.S).group(1).splitlines())
    assert (r["metriche"]["delta_iid_pp"], r["metriche"]["delta_contiguo_pp"]) == (float(d.group(1)), float(d.group(2)))
    assert r["metriche"]["giornata_peggiore"] == float(pegg.group(1))
    assert r["esito_script"] == r["script_dice"] == fm["esito_script"].strip()
