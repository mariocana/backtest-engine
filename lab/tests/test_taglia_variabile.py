"""Le basi per le strategie a taglia variabile e sotto-modelli indipendenti (18/12/2026): il judge ammette la
quantità frazionaria dichiarata dal report, lo slippage scala con la quantità, i trade FINE restano se la strategia lo
chiede, la quantità frazionaria sopravvive al caricamento. Ogni punto ha il suo gemello a flag spento: il comportamento
di prima. Senza dati del datalake: barre finte."""
from __future__ import annotations

import datetime as dt
import os
import tempfile

import pytest

import report as rep_xlsx
from dati import Barra
from lab import esecutore, giudice, report_mc, robustezza, slippage
from lab import live
from motore import Motore, Trade

T0 = dt.datetime(2024, 1, 8, 9, 0)
ST = {"simbolo": "BTCUSDT", "punto": 1.0, "comm_lato": 0.0, "comm_pct": 0.05, "tick": 0.1, "tf": (1,),
      "riscaldamento": 0, "notte": True}


def barra(k, o):
    return Barra(T0 + dt.timedelta(minutes=k), o, o + 0.5, o - 0.5, o, 1, [(o, o + 0.5, o - 0.5, o)])


class Fissa:
    """Entra con quantità diverse a ogni ingresso, mai esce: i trade finiscono con FINE."""
    p = {}

    def __init__(self, **kw):
        pass

    def su_barra(self, ctx):
        if ctx.i in (1, 3, 5):
            ctx.buy('DC%d' % ctx.i, 0.05 * ctx.i)


class FissaVariabile(Fissa):
    posizioni_per_nome = True
    taglia_variabile = True
    tieni_fine = True


def trade_finti(n=6, variabile=True):
    out = []
    for k in range(n):
        t = Trade(1, 0.05 * (k + 1) if variabile else 1, T0 + dt.timedelta(days=k), 100.0 + k, 'DC%d' % k)
        t.t_out, t.p_out, t.nome_out = T0 + dt.timedelta(days=k, hours=6), 103.0 + k * (-1) ** k, 'XDC%d' % k
        out.append(t)
    return out


def xlsx(classe, trades, tmp):
    path = os.path.join(tmp, "r.xlsx")
    rep_xlsx.scrivi(path, trades, dict(ST, classe=classe), {"FrazStop": 0.5}, "prova", "1 Minutes",
                    dt.date(2024, 1, 8), dt.date(2024, 2, 8))
    return path


# ------------------------------------------------------------------ punto 2: la taglia variabile al judge

def test_report_variabile_ammesso_dal_judge(tmp_path):
    p = xlsx(FissaVariabile, trade_finti(), str(tmp_path))
    r = giudice.giudica_costruzione("is", open(p, "rb").read())
    assert r["esito_script"] == "valido"
    assert not [x for x in r["prelim"] if "Size" in x[1] and x[0] == "NO"]
    assert any("Size VARIABILE per costruzione" in x[1] for x in r["prelim"])      # informativo, '?'
    assert not any("un controllo preliminare e' NO" in a for a in r["avvisi"])


def test_report_variabile_senza_flag_resta_invalido(tmp_path):
    """Il gemello: lo stesso report senza la dichiarazione della strategia è NO Size VARIABILE, come prima."""
    p = xlsx(Fissa, trade_finti(), str(tmp_path))
    r = giudice.giudica_costruzione("is", open(p, "rb").read())
    assert any(x[0] == "NO" and "Size VARIABILE" in x[1] for x in r["prelim"])
    assert any("un controllo preliminare e' NO" in a for a in r["avvisi"])


def test_s1_contratti_per_trade_variabili_non_sono_un_bug(tmp_path):
    p = xlsx(FissaVariabile, trade_finti(), str(tmp_path))
    x10 = os.path.join(str(tmp_path), "x10.xlsx")
    rep_xlsx.scrivi(x10, [_x10(t) for t in trade_finti()], dict(ST, classe=FissaVariabile), {"FrazStop": 0.5},
                    "prova", "1 Minutes", dt.date(2024, 1, 8), dt.date(2024, 2, 8))
    r = giudice.giudica_costruzione("s1", open(p, "rb").read(), x10=open(x10, "rb").read())
    assert r["esito_script"] == "passa", r["output"]
    assert "contratti per trade: variabile per costruzione" in r["output"]
    assert "scaling x10" in r["output"] and "OK   scaling x10" in r["output"]


def test_s1_senza_flag_quantita_diverse_restano_un_bug(tmp_path):
    p = xlsx(Fissa, trade_finti(), str(tmp_path))
    r = giudice.giudica_costruzione("s1", open(p, "rb").read())
    assert r["esito_script"] == "bug" and "NO   contratti per trade" in r["output"]


def _x10(t):
    y = Trade(t.lato, t.qta * 10, t.t_in, t.p_in, t.nome_in)
    y.t_out, y.p_out, y.nome_out = t.t_out, t.p_out, t.nome_out
    return y


def test_il_report_dichiara_la_taglia_solo_se_la_strategia_la_chiede(tmp_path):
    for classe, atteso in ((FissaVariabile, True), (Fissa, False)):
        p = xlsx(classe, trade_finti(), str(tmp_path))
        sett = report_mc.leggi(open(p, "rb").read()).settings
        assert slippage.taglia_variabile(sett) is atteso


def test_quantita_frazionaria_letta_dal_report_non_troncata(tmp_path):
    """report_mc leggeva int(0,05) = 0, poi 'or 1' = 1: il trade da 0,05 BTC diventava 1 BTC."""
    p = xlsx(FissaVariabile, trade_finti(), str(tmp_path))
    q = [t.qta for t in report_mc.leggi(open(p, "rb").read()).trade]
    assert q == pytest.approx([0.05 * (k + 1) for k in range(6)])
    p1 = xlsx(Fissa, trade_finti(variabile=False), str(tmp_path))
    q1 = [t.qta for t in report_mc.leggi(open(p1, "rb").read()).trade]
    assert q1 == [1] * 6 and all(type(x) is int for x in q1)               # gli interi di sempre restano interi


# ------------------------------------------------------------------ punto 3: lo slippage scala con la quantità

SETT = {"Symbol Name": "@BTCUSDT", "Point Value": "$1", "Commission": "Percent 0.05% of Trade Value per side"}


def test_slippage_per_trade_scala_con_la_quantita():
    s1, _ = slippage.da_aggiungere(SETT, 10)                         # un contratto intero = 1 BTC
    s005, _ = slippage.da_aggiungere(SETT, 10, 0.05)
    assert s1 == pytest.approx(2 * 10 * 0.1 * 1.0) and s005 == pytest.approx(s1 * 0.05)
    assert slippage.da_aggiungere(SETT, 10, 1) == slippage.da_aggiungere(SETT, 10)       # default invariato


def test_peso_solo_per_report_a_taglia_variabile():
    assert slippage.peso(SETT, 0.05) == 1.0 and slippage.peso(SETT, 3) == 1.0           # report di sempre: per contratto
    var = dict(SETT, Taglia="variabile")
    assert slippage.peso(var, 0.05) == 0.05 and slippage.peso(var, None) == 1.0


def test_costi_stress_scalano_con_la_quantita_e_il_default_e_quello_di_prima():
    d = [10.0, -4.0, 6.0]
    assert robustezza.costi(d, 2.0) == robustezza.costi(d, 2.0, pesi=None)
    base = robustezza.costi(d, 2.0)
    assert base[1]["netto"] == pytest.approx(sum(d) - 3 * 2.0)                          # x2: un costo in più per trade
    ps = robustezza.costi(d, 2.0, pesi=[0.5, 0.25, 1.0])
    assert ps[1]["netto"] == pytest.approx(sum(d) - 2.0 * (0.5 + 0.25 + 1.0))


def test_edge_lordo_x_costo_con_pesi():
    e = {"edge_lordo_min_x_costo": 3, "peggiori_12m_min_frazione_anno_medio": 0, "anni_min": 1, "anni_negativi_max": 9}
    datati = [("2024-01-01T00:00", 3.0), ("2024-02-01T00:00", 1.0)]
    senza = live.edge(datati, 2.0, e)["lordo_x_costo"]["valore"]
    assert senza == pytest.approx(((3 + 2) + (1 + 2)) / 2 / 2.0)
    con = live.edge(datati, 2.0, e, [0.5, 0.5])["lordo_x_costo"]["valore"]
    assert con == pytest.approx(((3 + 1.0) + (1 + 1.0)) / 2 / (2.0 * 0.5))


# ------------------------------------------------------------------ punto 4: i trade FINE restano (s1, IS, OOS, griglia)

BARRE = [barra(k, 100.0 + k) for k in range(8)]


def _gira(classe):
    tr, _ = esecutore._gira(dict(ST, classe=classe), dt.date(2024, 1, 8), dt.date(2024, 1, 8), {}, serie=[BARRE])
    return tr


def test_gira_tiene_i_fine_se_la_strategia_lo_chiede():
    assert [t.nome_out for t in _gira(FissaVariabile)] == ["FINE"] * 3
    assert [t.nome_in for t in _gira(FissaVariabile)] == ["DC1", "DC3", "DC5"]       # sotto-modelli indipendenti


def test_gira_toglie_i_fine_di_default():
    class Nuda(Fissa):
        pass
    assert _gira(Nuda) == []                                      # come prima: il trade a fine dati non è nel report


def test_con_fine_resta_com_e_per_il_modello_in_avanti():
    tr, _ = esecutore._gira(dict(ST, classe=Fissa), dt.date(2024, 1, 8), dt.date(2024, 1, 8), {}, con_fine=True,
                            serie=[BARRE])
    assert [t.nome_out for t in tr] == ["FINE"]


def _griglia(classe, monkeypatch):
    monkeypatch.setattr(esecutore, "_serie", lambda st, dal, al: [BARRE])
    req = {"motore": dict(ST), "dal": "2024-01-08", "al": "2024-01-08", "punti": [{"X": 1}], "intervalli": ["X"],
           "slippage_tick_per_lato": 10}

    class C(classe):
        pass
    default = {"X": 1}
    out = esecutore._griglia(req, dict(ST, classe=C), default)
    return out["metriche"]["punti"][0]


def test_griglia_conta_i_fine_con_slippage_scalato(monkeypatch):
    class Dati(FissaVariabile):
        def __init__(self, X=1):
            pass
    ris = _griglia(Dati, monkeypatch)
    assert ris["trade"] == 3
    # slippage: 2 lati x 10 tick x 0,1 $ per BTC, x quantità (0,05 x 1 + 3 + 5): scalato, non 3 volte 1 BTC
    lordo = sum(t.dollari(1.0, 0.0, 0.05) for t in _gira(Dati))
    assert ris["netto"] == pytest.approx(lordo - 2 * 10 * 0.1 * (0.05 + 0.15 + 0.25), abs=0.01)


def test_griglia_di_default_senza_fine(monkeypatch):
    class Dati(Fissa):
        def __init__(self, X=1):
            pass
    assert _griglia(Dati, monkeypatch)["trade"] == 0


# ------------------------------------------------------------------ il DB: la quantità frazionaria non si tronca

def test_migrazione_025_quantita_frazionaria(conn):
    """trade.qta e modello_trade.qta erano integer: un trade da 0,05 BTC non entrava (o, letto dal report, diventava 1)."""
    tipi = dict(conn.execute("SELECT table_name, data_type FROM information_schema.columns "
                             "WHERE column_name = 'qta' AND table_name IN ('trade', 'modello_trade')").fetchall())
    assert tipi == {"trade": "double precision", "modello_trade": "double precision"}


# ------------------------------------------------------------------ il resto: dal vivo e input del report

def test_dal_vivo_nelle_stesse_unita_del_base():
    from lab import dal_vivo
    tr = [{"t_out": "2024-01-01T10:00", "punti": 5.0, "qta": 0.5}, {"t_out": "2024-01-02T10:00", "punti": -2.0, "qta": 2}]
    per_contratto = dal_vivo._vivo(tr, 1.0, 0.3)                                 # default: come prima
    assert per_contratto == [("2024-01-01T10:00", pytest.approx(5.0 / 0.5 / 10 - 0.3)),
                             ("2024-01-02T10:00", pytest.approx(-2.0 / 2 / 10 - 0.3))]
    var = dal_vivo._vivo(tr, 1.0, 0.3, True)
    assert [v for _, v in var] == [pytest.approx((5.0 / 0.5 / 10 - 0.3) * 0.5), pytest.approx((-2.0 / 2 / 10 - 0.3) * 2)]


def test_la_riga_taglia_non_e_un_input_della_strategia():
    from lab import verdetti
    base = {"FrazStop": "0.5", "Fonte": "motore"}
    assert verdetti.firma_input(dict(base, Taglia="variabile")) == verdetti.firma_input(base)
