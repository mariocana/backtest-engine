"""I trade reali (PIANO-LIVE fase 2): fill finti della sentinella contro un modello finto di DPB e OBO su NQ, il
02/12/2026 (Chicago = UTC-6). DPB ha 2 micro nel conto, OBO 1."""
import datetime as dt
import json

import pytest

from lab import archivio, conti, impostazioni, storico, trade_reali
from lab.semina import TRADING_LAB, semina

pytestmark = pytest.mark.skipif(not archivio.disponibile(), reason="servono i report di MultiCharts nel Lab")
CID = "2026-12-02_prova_demo"
GIORNO = "2026-12-02"


def ct(ora: str, giorno: str = GIORNO) -> dt.datetime:
    return dt.datetime.fromisoformat(f"{giorno}T{ora}").replace(tzinfo=trade_reali.CT)


def _modello(conn, slug, trade, versione=1, dal=GIORNO, al=GIORNO, fino=None):
    mid = conn.execute("INSERT INTO modello (slug, codice_versione, dal, motore, replica) VALUES (%s, %s, %s, %s, '{}') "
                       "RETURNING id", (slug, versione, dal, json.dumps({"simbolo": "NQ", "tf": [5], "punto": 20}))).fetchone()[0]
    gid = conn.execute("INSERT INTO modello_giro (modello_id, al, fino, commit_motore, esito, trade) "
                       "VALUES (%s, %s, %s, 'x', 'ok', %s) RETURNING id", (mid, al, fino, len(trade))).fetchone()[0]
    for n, (lato, qta, t_in, t_out, punti) in enumerate(trade, 1):
        conn.execute("INSERT INTO modello_trade (giro_id, n, lato, qta, t_in, p_in, t_out, p_out, punti) "
                     "VALUES (%s,%s,%s,%s,%s,21000,%s,%s,%s)", (gid, n, lato, qta, f"{GIORNO}T{t_in}", f"{GIORNO}T{t_out}",
                                                                 21000 + lato * punti, punti))


class Diario:
    def __init__(self, conn):
        self.conn, self.riga = conn, 0
        self.pos: dict[str, float] = {}
        self.saldo, self.ts = 50000.0, None

    def scrivi(self, tipo, t, dati):
        self.riga += 1
        self.conn.execute("INSERT INTO sentinella_riga (file, riga, tipo, ts, account, conto, dati, seq) "
                          "VALUES ('t', %s, %s, %s, 'ACC', %s, %s, %s)",
                          (self.riga, tipo, t, CID, json.dumps({"tipo": tipo, **dati}), self.riga))

    def foto(self, t):
        self.scrivi("foto", t, {"equity": self.saldo, "posizioni": []})
        self.ts = t

    def fill(self, t, simbolo, qta, prezzo=21000.0, guadagno=0.0):
        prima = self.pos.get(simbolo, 0)
        self.scrivi("fill", t, {"ts_prima": (t - dt.timedelta(seconds=5)).astimezone(dt.timezone.utc).isoformat(),
                                "simbolo": simbolo, "qta_prima": prima, "qta_dopo": qta,
                                "prezzo_medio_prima": prezzo if prima else None, "prezzo_medio_dopo": prezzo if qta else None,
                                "saldo_chiuso_prima": self.saldo, "saldo_chiuso_dopo": self.saldo + guadagno,
                                "simboli_cambiati": 1})
        self.pos[simbolo], self.saldo = qta, self.saldo + guadagno


@pytest.fixture
def lab(conn):
    semina(conn, TRADING_LAB)
    storico.importa(conn, storico.piano([v for v in storico.MANIFESTO if v.slug in ("drift_pullback", "overnight_bias_orb")]))
    pe = impostazioni.ultima(conn, "prop_eval")
    conti.apri(conn, CID, "prop", {"prop": "lucidflex_50k", "prop_eval_versione": pe["versione"], "account_id": "ACC",
                                   "strategie": [{"slug": "drift_pullback", "micro": 2.0},
                                                 {"slug": "overnight_bias_orb", "micro": 1.0}],
                                   "prova": True}, "il demo", "mario")
    # un ingresso nel book di prima, chiuso il 20/11, e il python v1 sostituito dal v2: non devono contare
    _modello(conn, "drift_pullback", [], dal="2026-11-01", al="2026-11-20", fino="2026-11-21")
    _modello(conn, "drift_pullback", [(1, 1, "09:35", "10:05", 10)], versione=1)
    _modello(conn, "drift_pullback", [(1, 1, "09:35", "10:05", 10), (1, 1, "11:00", "11:30", 5), (1, 1, "12:30", "13:00", 4),
                                      (1, 1, "14:00", "14:30", 3), (1, 1, "15:00", "15:30", 2)], versione=2)
    _modello(conn, "overnight_bias_orb", [(1, 1, "11:00", "12:00", 6), (1, 2, "13:00", "13:30", 3), (1, 2, "15:00", "15:40", 1)])
    d = Diario(conn)
    minuto = ct("09:00")
    eventi = [  # (ora CT, simbolo, quantità dopo, guadagno)
        ("09:31:10", "MNQZ26", 2, 0), ("10:02:30", "MNQZ26", 0, 40.0),          # DPB #1 da solo
        ("10:57:00", "MNQZ26", 3, 0),                                           # DPB #2 + OBO #1 nello stesso momento
        ("11:27:00", "MNQZ26", 1, 20.0), ("11:57:00", "MNQZ26", 0, 12.0),
        ("12:27:00", "MNQZ26", 2, 0), ("13:27:00", "MNQZ26", 0, 14.0),         # alle 13:00 DPB esce e OBO entra: niente
        ("14:50:00", "MNQZ26", 1, 0), ("14:52:00", "MNQZ26", 0, -2.0),         # a mano
        ("14:57:00", "MNQZ26", 2, 0),                                           # DPB #5 o OBO #3: tutti e due +2
        ("15:10:00", "MESZ26", 1, 0),                                           # ES: nessun modello
    ]
    while minuto <= ct("16:00"):
        d.foto(minuto)
        for ora, sim, q, g in eventi:
            t = ct(ora)
            if minuto <= t < minuto + dt.timedelta(minutes=1):
                d.fill(t, sim, q, guadagno=g)
        minuto += dt.timedelta(minutes=1)
    d.fill(ct("09:00:10", "2026-12-03"), "MNQZ26", 4)                          # dopo il modello: in attesa
    return conn


def test_l_attribuzione_dei_fill(lab):
    r = trade_reali.calcola(lab, CID)
    f = [x for x in r["fill"] if x["tipo"] == "fill"]
    esiti = [(x["ts"][11:19], x["esito"], sorted((s["slug"][:3], s["evento"]) for s in x["strategie"])) for x in f]
    assert esiti == [
        ("15:31:10", "attribuito", [("dri", "ingresso")]),
        ("16:02:30", "attribuito", [("dri", "uscita")]),
        ("16:57:00", "attribuito", [("dri", "ingresso"), ("ove", "ingresso")]),
        ("17:27:00", "attribuito", [("dri", "uscita")]),
        ("17:57:00", "attribuito", [("ove", "uscita")]),
        ("18:27:00", "attribuito", [("dri", "ingresso")]),
        ("19:27:00", "attribuito", [("ove", "uscita")]),
        ("20:50:00", "non attribuito", []),
        ("20:52:00", "non attribuito", []),
        ("20:57:00", "da verificare", []),
        ("21:10:00", "senza modello", []),
        ("15:00:10", "in attesa del modello", []),
    ]
    assert f[2]["micro"] == 3 and f[9]["motivo"] == "più modi di spiegarlo"
    stati = {(t["slug"][:3], t["n"]): t["stato"] for t in r["trade"]}
    assert stati[("dri", 1)] == stati[("dri", 2)] == stati[("ove", 1)] == "eseguito"
    assert stati[("dri", 3)] == stati[("ove", 2)] == "netting"                 # l'uscita e l'ingresso annullati alle 13:00
    assert stati[("dri", 4)] == "mancato"
    t1 = next(t for t in r["trade"] if (t["slug"], t["n"]) == ("drift_pullback", 1))
    assert t1["punti_reali"] is not None and t1["punti_reali"] >= 10                # 40 $ su 2 micro: 10 punti più la commissione
    assert r["senza_modello"] == [] and set(r["modelli"]) == {"drift_pullback", "overnight_bias_orb"}
    assert len(r["modelli"]["drift_pullback"]) == 2                            # il chiuso e il v2, non il v1


def test_un_demo_non_conta_nei_totali_e_i_simboli(lab):
    t = conti.elenco(lab, "prop")["totali"]
    assert t["conti"] == 0                                                      # il conto di prova non conta
    assert trade_reali.radice("MNQZ26") == ("NQ", 1) and trade_reali.radice("MNQZ6") == ("NQ", 1)
    assert trade_reali.radice("NQH27.CME") == ("NQ", 10) and trade_reali.radice("MGCG27") == ("GC", 1)
    assert trade_reali.radice("ZBH27") is None
    estate = trade_reali._utc(dt.datetime(2026, 7, 1, 9, 30))                   # ora legale: Chicago = UTC-5
    inverno = trade_reali._utc(dt.datetime(2026, 12, 2, 9, 30))
    assert (estate.hour, inverno.hour) == (14, 15)


def test_il_doppione_di_multicharts_conta_una_volta():
    """14/12/2026, Paper Trader: la stessa posizione come MNQH27 (broker) e NQH27 (grafico), due fill nello stesso istante."""
    t = ct("11:29:44")
    base = {"account": "SIM 001", "qta_prima": 0, "qta_dopo": -1.0, "prezzo_medio_prima": None,
            "prezzo_medio_dopo": 26382.0, "simboli_cambiati": 2}
    righe = [("fill", t, base | {"simbolo": "MNQH27"}, None), ("fill", t, base | {"simbolo": "NQH27"}, None)]
    out = trade_reali.senza_doppioni(righe)
    assert [(r[2]["simbolo"], r[2]["simboli_cambiati"]) for r in out] == [("MNQH27", 1)]
    # un NQ vero (prezzo medio diverso, o un altro istante, o un altro mese) resta
    for altro in ({"prezzo_medio_dopo": 26390.0}, {"simbolo": "NQM27"}):
        righe = [("fill", t, base | {"simbolo": "MNQH27"}, None), ("fill", t, base | {"simbolo": "NQH27"} | altro, None)]
        assert len(trade_reali.senza_doppioni(righe)) == 2
    righe = [("fill", t, base | {"simbolo": "MNQH27"}, None), ("fill", ct("11:30:00"), base | {"simbolo": "NQH27"}, None)]
    assert len(trade_reali.senza_doppioni(righe)) == 2


def test_l_uscita_prende_il_saldo_aggiornato():
    """14/12/2026, Paper Trader: alla chiusura la posizione sparisce ma il P&L aperto del conto è ancora −291; il saldo
    giusto è nella riga dopo."""
    t = ct("13:03:34")
    doppia = [{"simbolo": s, "qta": -1.0, "prezzo_medio": 26382.0, "pnl_aperto": -293.5} for s in ("MNQH27", "NQH27")]
    assert trade_reali.saldo_aggiornato({"equity": 97503.0, "pnl_aperto": -293.5, "posizioni": doppia})
    vecchia = {"equity": 97505.5, "pnl_aperto": -291.0, "posizioni": []}
    assert not trade_reali.saldo_aggiornato(vecchia)
    dopo = {"equity": 97505.0, "pnl_aperto": 0.0, "posizioni": []}
    assert trade_reali.saldo_dopo([(t, vecchia), (ct("13:04:37"), dopo)], t, 97796.5) == 97505.0
    assert trade_reali.saldo_dopo([(t, vecchia)], t, 97796.5) is None                 # nessuna foto buona: niente prezzo
    assert trade_reali.saldo_dopo([(t, dopo)], t, 97505.0) == 97505.0                 # la foto del fill è già giusta
    assert trade_reali.saldo_dopo([], t, 97796.5) == 97796.5                          # diari senza la foto del fill
    # il prezzo d'uscita: −291,50 $ su 1 MNQ (2 $ a punto) da 26.382 corto, senza commissione
    f = {"qta_prima": -1.0, "qta_dopo": 0, "prezzo_medio_prima": 26382.0, "saldo_chiuso_prima": 97796.5,
         "saldo_chiuso_dopo": 97505.0, "simboli_cambiati": 1}
    assert trade_reali._prezzo(f, 0, 2.0) == (26527.75, True)
    assert trade_reali._prezzo(f | {"saldo_chiuso_dopo": None}, 0, 2.0) == (None, True)
