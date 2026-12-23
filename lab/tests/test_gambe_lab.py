"""Le gambe parziali (ribilanciamento, 18/12/2026) viste dal Lab: il report le accetta, il judge anche, lo slippage si
paga su ogni eseguito, i trade FINE restano se la strategia lo chiede, le righe del modello hanno lo stesso P&L.
Ogni punto ha il suo gemello a flag spento. Senza dati del datalake: barre finte."""
from __future__ import annotations

import datetime as dt
import os

import pytest

import report as rep_xlsx
from dati import Barra
from lab import esecutore, giudice, report_mc, slippage, verdetti
from motore import Motore

T0 = dt.datetime(2024, 1, 8, 9, 0)
ST = {"simbolo": "BTCUSDT", "punto": 1.0, "comm_lato": 0.0, "comm_pct": 0.05, "tick": 0.1, "tf": (1,),
      "riscaldamento": 0, "notte": True}


def barra(k, o):
    return Barra(T0 + dt.timedelta(minutes=k), o, o + 0.5, o - 0.5, o, 1, [(o, o + 0.5, o - 0.5, o)])


BARRE = [barra(k, 100.0 + k) for k in range(12)]


class Ribil:
    """Due sotto-posizioni: A (1,0 -> 1,5 -> 0,75, esce) e B (0,5 -> 0,25, resta aperta fino a FINE)."""
    p = {}
    posizioni_per_nome = True
    gambe_parziali = True
    taglia_variabile = True
    tieni_fine = True

    def __init__(self, **kw):
        pass

    def su_barra(self, ctx):
        piano = {0: [("buy", ("A", 1.0)), ("buy", ("B", 0.5))], 2: [("ribilancia", ("A", 1.5))],
                 4: [("ribilancia", ("B", 0.25))], 5: [("ribilancia", ("A", 0.75))], 8: [("sell", ("XA",), {"da": "A"})]}
        for m, a, *kw in piano.get(ctx.i, []):
            getattr(ctx, m)(*a, **(kw[0] if kw else {}))


class RibilSenzaFine(Ribil):
    tieni_fine = False


def trades(classe=Ribil):
    return Motore(BARRE, classe(), punto=1.0, comm_lato=0.0, comm_pct=0.05, tick=0.1, esci_a_chiusura=False).gira()


def molti(n=4, molt=1):
    """2n trade (le due sotto-posizioni, ripetute a giorni diversi), che il judge vuole piu' di due."""
    out = []
    for k in range(n):
        d = dt.timedelta(days=3 * k)
        for t in Motore(BARRE, Ribil(), punto=1.0, comm_lato=0.0, comm_pct=0.05, tick=0.1, esci_a_chiusura=False,
                        molt=molt).gira():
            t.t_in += d
            t.t_out += d
            t.fills = [(f[0] + d, *f[1:]) for f in t.fills]
            out.append(t)
    return out


def xlsx(classe, tr, tmp, nome="r.xlsx"):
    path = os.path.join(tmp, nome)
    rep_xlsx.scrivi(path, tr, dict(ST, classe=classe), {"FrazStop": 0.5}, "prova", "1 Minutes",
                    dt.date(2024, 1, 8), dt.date(2024, 2, 8))
    return path


def test_il_report_dichiara_taglia_e_gambe_e_ha_il_pnl_di_tutti_gli_eseguiti(tmp_path):
    tr = trades()
    p = xlsx(Ribil, tr, str(tmp_path))
    r = report_mc.leggi(open(p, "rb").read())
    assert slippage.taglia_variabile(r.settings) and r.settings["Gambe"].startswith("parziali")
    assert len(r.trade) == 2                                       # i trade restano uno per coppia
    for rt, t in zip(r.trade, tr):
        assert rt.profitto == pytest.approx(t.dollari(1.0, 0.0, 0.05))
        assert rt.qta == pytest.approx(t.qta_eq)
    assert r.netto == pytest.approx(round(sum(t.dollari(1.0, 0.0, 0.05) for t in tr), 2))


def test_gambe_implica_taglia_variabile_anche_senza_l_attributo(tmp_path):
    class Solo(Ribil):
        taglia_variabile = False
    sett = report_mc.leggi(open(xlsx(Solo, trades(Solo), str(tmp_path)), "rb").read()).settings
    assert slippage.taglia_variabile(sett)


def test_il_foglio_fills_ha_ogni_eseguito_e_i_giudici_non_lo_leggono(tmp_path):
    import openpyxl
    p = xlsx(Ribil, trades(), str(tmp_path))
    righe = list(openpyxl.load_workbook(p)["Fills"].iter_rows(values_only=True))
    a = [r for r in righe[1:] if r[0] == 1]
    assert [(r[3], r[4], r[5]) for r in a] == [("A", 101.0, 1.0), ("A", 103.0, 0.5), ("A", 106.0, -0.75),
                                               ("XA", 109.0, -0.75)]


def test_senza_il_flag_il_report_e_quello_di_prima(tmp_path):
    class Piana(Ribil):
        gambe_parziali = False
        taglia_variabile = False
        posizioni_per_nome = True

        def su_barra(self, ctx):
            if ctx.i == 0:
                ctx.buy("A", 1)
            if ctx.i == 4:
                ctx.sell("XA", da="A")
    tr = trades(Piana)
    p = xlsx(Piana, tr, str(tmp_path))
    import openpyxl
    assert "Fills" not in openpyxl.load_workbook(p).sheetnames
    sett = report_mc.leggi(open(p, "rb").read()).settings
    assert "Gambe" not in sett and not slippage.taglia_variabile(sett)


def test_il_judge_accetta_le_gambe(tmp_path):
    p = xlsx(Ribil, molti(), str(tmp_path))
    r = giudice.giudica_costruzione("is", open(p, "rb").read())
    assert r["esito_script"] == "valido", r["output"]
    assert not [x for x in r["prelim"] if x[0] == "NO" and "Size" in x[1]]
    assert any("Gambe PARZIALI" in x[1] for x in r["prelim"])


def test_il_judge_s1_non_prende_le_quantita_per_un_bug(tmp_path):
    p = xlsx(Ribil, molti(), str(tmp_path))
    x10 = xlsx(Ribil, molti(molt=10), str(tmp_path), "x10.xlsx")
    r = giudice.giudica_costruzione("s1", open(p, "rb").read(), x10=open(x10, "rb").read())
    assert "contratti per trade: variabile per costruzione" in r["output"]
    assert "NO   contratti per trade" not in r["output"]
    assert "OK   scaling x10" in r["output"], r["output"]


def test_la_riga_gambe_non_e_un_input_della_strategia():
    base = {"FrazStop": "0.5", "Fonte": "motore"}
    assert verdetti.firma_input(dict(base, Taglia="variabile", Gambe="parziali (3 eseguiti)")) == verdetti.firma_input(base)


# ------------------------------------------------------------------ lo slippage su ogni eseguito

SETT = {"Symbol Name": "@BTCUSDT", "Point Value": "$1", "Taglia": "variabile",
        "Commission": "Percent 0.05% of Trade Value per side"}


def test_slippage_del_report_e_su_ogni_eseguito(tmp_path):
    tr = trades()
    r = report_mc.leggi(open(xlsx(Ribil, tr, str(tmp_path)), "rb").read())
    for rt, t in zip(r.trade, tr):
        s, _ = slippage.da_aggiungere(SETT, 10, rt.qta)
        eseguito = sum(abs(f[2]) for f in t.fills) + t.qta                  # ingresso, gambe e uscita
        assert s == pytest.approx(10 * 0.1 * 1.0 * eseguito)
        # con i pesi del Lab: (profitto / qta - slippage per contratto) x qta = profitto - slippage del trade
        slip1, _ = slippage.da_aggiungere(SETT, 10)
        assert (rt.profitto / rt.qta - slip1) * slippage.peso(SETT, rt.qta) == pytest.approx(rt.profitto - s)


def test_senza_gambe_in_calo_lo_slippage_e_quello_di_sempre():
    from motore import Trade
    t = Trade(1, 0.5, T0, 100.0, "A")
    t.t_out, t.p_out, t.nome_out = T0, 110.0, "X"
    assert t.qta_eq == t.qta == 0.5
    assert slippage.per_trade(10, 0.1, 1.0, t.qta_eq) == slippage.per_trade(10, 0.1, 1.0, 0.5)


# ------------------------------------------------------------------ FINE, griglia, modello

def _gira(classe):
    tr, _ = esecutore._gira(dict(ST, classe=classe), dt.date(2024, 1, 8), dt.date(2024, 1, 8), {}, serie=[BARRE])
    return tr


def test_tieni_fine_conserva_la_sotto_posizione_con_le_sue_gambe():
    tr = _gira(Ribil)
    assert [(t.nome_in, t.nome_out) for t in tr] == [("A", "XA"), ("B", "FINE")]
    b = tr[1]
    assert [f[2] for f in b.fills] == [0.5, -0.25] and b.qta == 0.25 and b.parziali
    assert b.lordo == pytest.approx(-0.5 * 101 + 0.25 * 105 + 0.25 * BARRE[-1].c)


def test_senza_tieni_fine_il_trade_fine_con_le_gambe_e_tolto():
    assert [t.nome_in for t in _gira(RibilSenzaFine)] == ["A"]


def _griglia(classe, monkeypatch):
    monkeypatch.setattr(esecutore, "_serie", lambda st, dal, al: [BARRE])
    req = {"motore": dict(ST), "dal": "2024-01-08", "al": "2024-01-08", "punti": [{"X": 1}], "intervalli": ["X"],
           "slippage_tick_per_lato": 10}

    class C(classe):
        def __init__(self, X=1):
            pass
    return esecutore._griglia(req, dict(ST, classe=C), {"X": 1})["metriche"]["punti"][0]


def test_griglia_paga_lo_slippage_su_ogni_eseguito(monkeypatch):
    ris = _griglia(Ribil, monkeypatch)
    tr = _gira(Ribil)
    assert ris["trade"] == 2
    lordo = sum(t.dollari(1.0, 0.0, 0.05) for t in tr)
    eseguito = sum(t.volume for t in tr)
    assert eseguito == pytest.approx((1 + 0.5 + 0.75 + 0.75) + (0.5 + 0.25 + 0.25))
    assert ris["netto"] == pytest.approx(lordo - 10 * 0.1 * 1.0 * eseguito, abs=0.01)


def test_righe_del_modello_hanno_lo_stesso_pnl_dei_trade():
    for t in _gira(Ribil):
        q, p_in = esecutore._qta_p_in(t)
        assert (t.p_out - p_in) * t.lato * q == pytest.approx(t.lordo)
    from motore import Trade
    t = Trade(1, 0.5, T0, 100.0, "A")
    t.t_out, t.p_out, t.nome_out = T0, 110.0, "X"
    assert esecutore._qta_p_in(t) == (0.5, 100.0)                  # senza gambe in calo: come prima
