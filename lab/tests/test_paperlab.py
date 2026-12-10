"""Il Paperlab (fase 8, 10/12/2026). Il genoma si prova su barre sintetiche: il Paperlab non gira mai sulla storia."""
import datetime as dt
import random

import pytest

import dati
from motore import Motore
from lab import catena, paperlab, strategie, verdetti
from lab import paperlab_genoma as pg
from lab.semina import TRADING_LAB, semina


def barre_finte(giorni=45, seme=1, tf=15):
    """Giorni feriali da 00:15 a 16:00 (Chicago) a 15 minuti, con giorni di trend e giorni laterali."""
    rng, out, p = random.Random(seme), [], 15000.0
    d = dt.date(2026, 1, 5)
    while len({b.data for b in out}) < giorni:
        if d.weekday() < 5:
            spinta = rng.choice([-6.0, -2.0, 0.0, 2.0, 6.0])
            t = dt.datetime.combine(d, dt.time(0, 0))
            while True:
                t += dt.timedelta(minutes=tf)
                if t.hour * 100 + t.minute > 1600:
                    break
                o = p
                c = o + spinta + rng.gauss(0, 12)
                h, l = max(o, c) + abs(rng.gauss(0, 6)), min(o, c) - abs(rng.gauss(0, 6))
                sub = [(o, max(o, (o + c) / 2), min(o, (o + c) / 2), (o + c) / 2), ((o + c) / 2, h, l, c)]
                out.append(dati.Barra(t, o, h, l, c, rng.randint(100, 1000), sub, t - dt.timedelta(minutes=tf - 1)))
                p = c
        d += dt.timedelta(days=1)
    return out


def gira(barre, **geni):
    m = Motore(barre, pg.Genoma(**paperlab.parametri(dict(paperlab.casuale(random.Random(0)), **geni))),
               punto=20.0, comm_lato=0.0, tick=0.25)
    return m.gira(dt.datetime.combine(barre[0].data + dt.timedelta(days=25), dt.time(0, 0)))


@pytest.mark.parametrize("ingresso", pg.INGRESSI)
def test_ogni_ingresso_opera_esce_in_giornata_e_non_guarda_avanti(ingresso):
    b = barre_finte()
    base = dict(mercato="NQ", tf=15, Ingresso=ingresso, Verso=0, FiltroBias=0, FiltroADX=0, FiltroVWAP=0,
                FiltroBarra=0, InizioMin=0, FineMin=300, FlatMin=30, MaxTrade=3, StopK=0.5, TargetRR=2,
                NoiseK=0.2, DriftPct=0.05, DriftBars=2, PullbackBars=6, ORMin=15)
    tr = gira(b, **base)
    assert tr, ingresso
    assert all(t.t_out.date() == t.t_in.date() for t in tr)                     # dentro la giornata
    assert all(t.t_out.hour * 100 + t.t_out.minute <= 1500 for t in tr)         # flat entro la chiusura RTH
    taglio = b[len(b) * 3 // 4].t                                               # niente sguardo avanti: le barre
    corte = [x for x in b if x.t <= taglio]                                     # dopo il taglio non cambiano prima
    prima = [(t.t_in, t.lato, t.p_in, t.t_out, t.p_out) for t in gira(corte, **base) if t.t_out < taglio]
    assert prima == [(t.t_in, t.lato, t.p_in, t.t_out, t.p_out) for t in tr if t.t_out < taglio]


def test_genomi_puri():
    a = paperlab.normalizza(dict(paperlab.SEMI[1], ORMin=60, DriftBars=6, Stop="range"))
    assert paperlab.impronta(a) == paperlab.impronta(paperlab.SEMI[1])          # i geni che non contano non contano
    assert a["Stop"] == "atr" and "NOISE0.3L" in paperlab.nome(a) and "VWAP" in paperlab.regole(a)
    rng = random.Random(3)
    figli = {paperlab.impronta(paperlab.incrocio(rng, paperlab.SEMI[0], paperlab.SEMI[3])) for _ in range(50)}
    assert len(figli) > 5
    assert paperlab.llr([10.0] * 30) == 0.0 and paperlab.llr([1.0]) == 0.0
    buoni = [20.0, -10.0, 25.0, 15.0, -5.0, 30.0] * 5
    assert paperlab.llr(buoni) > paperlab.SOPRA and paperlab.llr([-x for x in buoni]) < paperlab.SOTTO
    m = paperlab.metriche([("2026-12-10T10:00", 20.0), ("2026-12-10T11:00", -10.0), ("2026-12-11T10:00", 5.0)],
                          "2026-12-11")
    assert (m["trade"], m["netto"], m["max_dd"], m["oggi"], m["pf"]) == (3, 15.0, 10.0, 5.0, 2.5)
    assert paperlab.stato(m) == "SEED"
    assert paperlab.stato(paperlab.metriche([("x", v) for v in buoni], None)) == "CANDIDATE"


def _risultati(conn, stati: dict[str, list[float]], al="2026-12-10"):
    """Un giro finto: le metriche dai P&L dati, senza il motore."""
    for mer in paperlab.MERCATI:
        (gid,) = conn.execute("INSERT INTO paperlab_giro (mercato, al, impronta, commit_motore, esito) "
                              "VALUES (%s,%s,'[]','test','ok') RETURNING id", (mer, al)).fetchone()
        for v in paperlab._vivi(conn, mer):
            x = stati.get(v["id"], [])
            met = paperlab.metriche([(f"{al}T10:00", d) for d in x], al)
            conn.execute("INSERT INTO paperlab_risultato VALUES (%s,%s,'[]','[]',%s,%s)",
                         (gid, v["id"], paperlab.json.dumps(met), paperlab.stato(met)))


def test_evoluzione_ritiri_pin_proposta_e_k(conn):
    semina(conn, TRADING_LAB)
    g0 = paperlab.evolvi(conn, "lab", dt.date(2026, 12, 9))
    assert g0 == {"generazione": 0, "per_giorno": "2026-12-09", "nati": 40, "ritirati": 0, "genomi_provati": 40}
    vivi = paperlab._vivi(conn)
    assert len(vivi) == 40 and sum(v["origine"] == "seme" for v in vivi) == 4
    assert {v["nato_il"] for v in vivi} == {dt.date(2026, 12, 10)}                # in paper dal giorno dopo
    ids = [v["id"] for v in vivi]
    buoni = [20.0, -10.0, 25.0, 15.0, -5.0, 30.0] * 5
    stati = {ids[0]: buoni, ids[1]: buoni, ids[2]: [-x for x in buoni], ids[3]: [-x for x in buoni],
             ids[4]: [5.0, -5.0] * 6}
    paperlab.segna(conn, ids[3], "pin", "lo guardo", "mario")
    _risultati(conn, stati)
    el = {g["id"]: g for g in paperlab.elenco(conn)["genomi"]}
    assert el[ids[0]]["stato"] == "CANDIDATE" and el[ids[2]]["stato"] == "RETIRED" and el[ids[4]]["stato"] == "WATCH"

    g1 = paperlab.evolvi(conn, "mario")
    assert g1["generazione"] == 1 and g1["ritirati"] == 1 and g1["nati"] == 1       # il pin tiene ids[3]
    nuovi = [v for v in paperlab._vivi(conn) if v["generazione"] == 1]
    assert len(paperlab._vivi(conn)) == 40 and nuovi[0]["nato_il"] == dt.date(2026, 12, 11)
    assert ids[2] not in {v["id"] for v in paperlab._vivi(conn)} and ids[3] in {v["id"] for v in paperlab._vivi(conn)}
    with pytest.raises(strategie.Doppione):
        paperlab.segna(conn, ids[2], "ritiro", None, "mario")

    with pytest.raises(paperlab.Rifiutata, match="CANDIDATE"):
        paperlab.proponi(conn, ids[4], None, "mario")
    p = paperlab.proponi(conn, ids[0], "da provare", "mario")
    assert p["genomi_provati"] == 41 and abs(p["falsi_attesi"] - 2.05) < 0.1 and p["paper_dal"] == "2026-12-10"
    assert "Ingresso:" in p["regole"]
    ev = catena.voci(conn, "paperlab")
    assert [e["kind"] for e in ev] == ["generazione", "generazione", "proposta"]
    assert all("netto" not in e and "llr" not in e for e in ev)                     # la catena non porta P&L
    assert catena.verifica(conn, "paperlab")["ok"]

    strategie.crea(conn, "paper_idea", "dal Paperlab", "user", "intraday", "NQ")
    with pytest.raises(strategie.Rifiutata, match="paperlab"):
        strategie.crea(conn, "paper_idea2", "t", "user", "intraday", "NQ", catena_="paperlab")
    assert verdetti.prove_paperlab(conn, "paper_idea") == 0
    paperlab.collega(conn, p["id"], "paper_idea", "mario")
    assert verdetti.prove_paperlab(conn, "paper_idea") == 41                      # nel k della famiglia
    with pytest.raises(strategie.Doppione):
        paperlab.collega(conn, p["id"], "paper_idea", "mario")
