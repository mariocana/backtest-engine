"""Fasi 5 e 5b del piano del live (09/12/2026): il rischio di rovina del conto personale (rovina_sim), gli scenari
della giornata e la size proposta (book_sim), il funded passo per passo (funded_sim). Sui simulatori puri, senza
report: i giorni sono liste di (P&L, minimo dentro il trade) per micro."""
import importlib
import random
import sys

import pytest

from lab import giudice

sys.path.insert(0, str(giudice.GIUDICI))
rv = importlib.import_module("rovina_sim")
bs = importlib.import_module("book_sim")
ps = importlib.import_module("prop_sim")
fs = importlib.import_module("funded_sim")


def _giorni(n=300, seme=5):
    rnd = random.Random(seme)
    out = []
    for i in range(n):
        if i % 4 == 3:
            out.append([])                                     # un feriale senza trade
            continue
        tr = []
        for _ in range(rnd.randint(1, 3)):
            t = rnd.choice([40.0, 40.0, -35.0])
            tr.append(ps.Trade(t, min(0.0, t) - rnd.choice([0.0, 20.0])))
        out.append(tr)
    return out


def test_rovina_lineare_con_la_size_e_mai_in_calo():
    gg = _giorni()
    r = rv.misura(gg, 10_000, 20, 5, True, n=400, size=range(1, 11), micro_base=2)
    rischio = [x["rischio"] for x in r["righe"]]
    assert rischio == sorted(rischio) and rischio[0] < rischio[-1]
    # l'oracolo: rovina a ×k vuol dire drawdown a ×1 >= rovina / k, sugli stessi percorsi
    G = [rv.giorno(t) for t in gg]
    dd1 = [rv.percorso_x1(idx, G, True)[-1][1] for idx in rv.percorsi(len(G), 400)]
    for x in r["righe"]:
        assert x["rischio"] == pytest.approx(100 * sum(d * x["size"] >= 2000 for d in dd1) / 400)
    assert r["righe"][2]["micro"] == 6 and r["righe"][2]["margine"] == 600
    # la size sicura: l'ultima prima di superare il limite; il conto minimo per ×1 è un quantile del drawdown a ×1
    oltre = next((x["size"] for x in r["righe"] if x["rischio"] > 5), None)
    assert r["size_sicura"] == (oltre - 1 if oltre else 10) or (oltre == 1 and r["size_sicura"] is None)
    assert r["conto_min_x1"] == pytest.approx(sorted(dd1)[round(0.95 * 399)] / 0.20)


def test_la_rovina_si_misura_dentro_il_giorno_e_chiude_allo_stop():
    # un giorno che scende di 900 dentro il trade e chiude a +100: con una rovina di 500 il conto è rovinato
    gg = [[ps.Trade(100.0, -900.0)]] + [[] for _ in range(9)]
    r = rv.misura(gg, 10_000, 5, 1, False, n=50, size=[1], orizzonte=10, blocco=10)
    x = r["righe"][0]
    assert x["rischio"] == 100 and x["tipico"] == -500 and x["dd_tipico"] == 500
    assert r["size_sicura"] is None                       # già ×1 non è sicura
    g = rv.giorno([ps.Trade(50.0, -10.0), ps.Trade(-80.0, -120.0), ps.Trade(30.0, 0.0)])
    assert g == (0.0, -70.0, 120.0, 50.0)                 # P&L, punto più basso, drawdown dentro (50 → −70), massimo


def test_scenari_della_giornata_e_proposta():
    gg = _giorni(60)
    pnl = [sum(t for t, _ in d) for d in gg]
    s = bs.scenari(gg, pnl)
    assert s["peggiore_dentro"] <= min(pnl) <= s["giorno_p5"] <= s["atteso"] <= s["giorno_p95"] <= s["migliore"]
    righe = [dict(iid=60, costo=200, oltre_dll=True, oltre_max_micro=False),     # la migliore, ma oltre il DLL
             dict(iid=50, costo=250, oltre_dll=False, oltre_max_micro=False),
             dict(iid=55, costo=220, oltre_dll=False, oltre_max_micro=True),
             dict(iid=40, costo=300, oltre_dll=False, oltre_max_micro=False)]
    assert bs.proposta(righe) == 1
    assert bs.proposta([dict(r, costo=None) for r in righe]) == 1          # senza prezzo: il pass rate più alto
    assert bs.proposta([dict(iid=0, costo=None, oltre_dll=False, oltre_max_micro=False)]) is None


def test_funded_passo_per_passo():
    R = dict(conto=50_000, mll=2_000, lock_sopra_conto=100, lock_oltre=2_100, dll=0, giorni_qual=5, giorno_min=150,
             payout_min=500, payout_max=2_000, payout_quota=0.5, split=0.9, payout_n=6, nome="prova")
    gg = [[ps.Trade(x, min(0.0, x))] for x in ([400.0] * 3 + [-300.0])] * 20
    m = fs.misura(gg, R, 1000, n=300)
    assert m["passi"] and m["passi"][0]["pct"] == pytest.approx(m["almeno1"])
    pct = [p["pct"] for p in m["passi"]]
    assert pct == sorted(pct, reverse=True)
    giorni = [p["giorno"] for p in m["passi"]]
    assert giorni == sorted(giorni)
    assert 0 <= m["bruciati_prima"] <= m["bruciati"]
