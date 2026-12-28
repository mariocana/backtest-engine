"""Il Paperlab (fase 8 del piano del live, 10/12/2026): un algoritmo genetico che combina pezzi delle strategie con il
Python nel motore (lab/paperlab_genoma.py) su NQ, ES, GC e CL, e li fa girare in paper solo sui giorni nuovi.

- **Solo giorni nuovi.** Un genoma nasce il giorno dopo l'ultimo giorno completo dei dati e gira da lì: prima c'è
  solo il riscaldamento. Nessun genoma gira sulla storia: sarebbe cercare nella storia, quello che il Lab evita.
- **Il test sequenziale** (la colonna LLR): sui trade per micro, al netto dei costi, il log del rapporto di
  verosimiglianza di Wald fra "media 0" e "media EFFETTO x deviazione standard", con la deviazione stimata dai trade
  del genoma: LLR = EFFETTO x somma / sd - n x EFFETTO^2 / 2. Sopra ln((1-BETA)/ALFA) il genoma è CANDIDATE, sotto
  ln(BETA/(1-ALFA)) è RETIRED; con meno di TRADE_MIN trade è SEED, altrimenti WATCH. Con ALFA 0,05 su molti genomi
  qualche CANDIDATE è un falso positivo: il Paperlab mostra quanti se ne aspettano (ALFA x genomi provati).
- **Una generazione al giorno**, quando arriva un giorno di dati nuovo (o con EVOLVE): si ritirano i RETIRED dal
  test, i genomi oltre ETA_MAX feriali senza esito e, se servono posti, i peggiori per LLR; poi la popolazione torna a
  POPOLAZIONE con incroci (torneo sull'LLR, incrocio uniforme e mutazione) e una quota di genomi nuovi a caso. Il
  caso ha il seme della generazione: si rifà uguale. Un genoma nasce una volta sola: l'impronta dei geni conta anche
  i ritirati. PINNED (Mario) non si ritira.
- **Non promuove niente.** PROPONI scrive una proposta con le regole a parole, i genomi provati fino a quel momento
  e la finestra del paper. L'idea la crea Mario (o /lab) e riparte da s1; COLLEGA mette sull'idea il numero di
  genomi provati, che entra nel k della famiglia (lab/verdetti.k_famiglia). I trade in paper non vanno mai in
  report, modello, dal vivo, simulatore o prove d'ingresso.
- I trade sono per 1 contratto, crudi; le metriche sono per 1 micro con la commissione del micro di commissioni_base
  e lo slippage del perimetro.

Tabelle: lab/migrazioni/021_paperlab.sql. Il giro gira nel processo separato delle run (tipo "paperlab").
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import logging
import math
import random
import statistics as st
import threading
from pathlib import Path

import psycopg

from lab import catena, freschezza, impostazioni, run, simulatore, slippage, strategie

log = logging.getLogger("lab.paperlab")
OGNI_S = 600.0
BLOCCO = 0x7061706572                              # pg_advisory_lock: un giro (o un'evoluzione) alla volta
SEME = 20261210
POPOLAZIONE, QUOTA_NUOVI, MUTAZIONE, TORNEO = 40, 0.3, 0.15, 3
ALFA, BETA, EFFETTO, TRADE_MIN, ETA_MAX = 0.05, 0.20, 0.25, 10, 250
SOPRA, SOTTO = math.log((1 - BETA) / ALFA), math.log(BETA / (1 - ALFA))
RISCALDAMENTO = 40                                 # giorni di calendario: l'ATR di 15 giorni e l'ADX
CODICE = Path(__file__).with_name("paperlab_genoma.py")
_ULTIMO: dict = {}

MERCATI = {
    "NQ": dict(punto=20.0, tick=0.25, comm_lato=7.5, rth=(830, 1500)),
    "ES": dict(punto=50.0, tick=0.25, comm_lato=15.0, rth=(830, 1500)),
    "GC": dict(punto=100.0, tick=0.10, comm_lato=12.5, rth=(720, 1230)),
    "CL": dict(punto=1000.0, tick=0.01, comm_lato=7.5, rth=(800, 1330)),
}
SPAZIO = {
    "mercato": list(MERCATI), "tf": [15, 30],
    "Ingresso": ["or_breakout", "noise_break", "range_stop", "vwap_pullback"],
    "ORMin": [15, 30, 60], "NoiseK": [0.2, 0.3, 0.4, 0.6], "DriftBars": [2, 4, 6], "DriftPct": [0.05, 0.1, 0.2],
    "PullbackBars": [2, 4, 6], "Verso": [0, 1, -1],
    "FiltroBias": [0, 1], "FiltroADX": [0, 1], "ADXMin": [15, 20, 25], "FiltroVWAP": [0, 1], "FiltroBarra": [0, 1],
    "Stop": ["atr", "range"], "StopK": [0.2, 0.3, 0.5, 0.75, 1.0], "TargetRR": [0, 1, 1.5, 2, 3],
    "UscitaVWAP": [0, 3, 5, 7], "InizioMin": [0, 15, 30, 60], "FineMin": [120, 210, 300],
    "FlatMin": [15, 30, 60], "MaxTrade": [1, 2, 3],
}
# i quattro semi della generazione 0: le strategie del book tradotte nei pezzi (approssimate, non le stesse)
SEMI = [
    dict(mercato="NQ", tf=15, Ingresso="or_breakout", ORMin=15, Verso=0, FiltroBias=1, FiltroADX=1, ADXMin=20,
         FiltroVWAP=0, FiltroBarra=1, Stop="atr", StopK=0.3, TargetRR=3, UscitaVWAP=0, InizioMin=0, FineMin=210,
         FlatMin=30, MaxTrade=3),                                                           # da overnight_bias_orb
    dict(mercato="NQ", tf=30, Ingresso="noise_break", NoiseK=0.3, Verso=1, FiltroBias=0, FiltroADX=0,
         FiltroVWAP=1, FiltroBarra=0, Stop="atr", StopK=0.2, TargetRR=1, UscitaVWAP=7, InizioMin=60, FineMin=300,
         FlatMin=30, MaxTrade=3),                                                           # da vaultbreak_v8
    dict(mercato="GC", tf=15, Ingresso="range_stop", Verso=0, FiltroBias=0, FiltroADX=0, FiltroVWAP=0,
         FiltroBarra=0, Stop="range", StopK=1.0, TargetRR=0, UscitaVWAP=0, InizioMin=0, FineMin=120, FlatMin=60,
         MaxTrade=1),                                                                       # da gold_asian_range_pct1
    dict(mercato="NQ", tf=15, Ingresso="vwap_pullback", DriftBars=4, DriftPct=0.1, PullbackBars=6, Verso=0,
         FiltroBias=0, FiltroADX=0, FiltroVWAP=0, FiltroBarra=0, Stop="atr", StopK=0.3, TargetRR=1.5,
         UscitaVWAP=0, InizioMin=0, FineMin=300, FlatMin=30, MaxTrade=3),                   # da drift_pullback
]
RILEVANTI = {"ORMin": ("or_breakout",), "NoiseK": ("noise_break",), "DriftBars": ("vwap_pullback",),
             "DriftPct": ("vwap_pullback",), "PullbackBars": ("vwap_pullback",)}


class Rifiutata(strategie.Rifiutata):
    pass


# ---------------------------------------------------------------- i genomi

def _difetto():
    from lab import paperlab_genoma as g
    return g.DEFAULT


def normalizza(geni: dict) -> dict:
    """Tutti i geni, con quelli che non contano per l'ingresso al valore di default: due genomi che fanno la stessa
    cosa hanno la stessa impronta."""
    d = _difetto()
    out = {k: geni.get(k, d.get(k, SPAZIO[k][0])) for k in SPAZIO}
    for k, ingressi in RILEVANTI.items():
        if out["Ingresso"] not in ingressi:
            out[k] = d[k]
    if not out["FiltroADX"]:
        out["ADXMin"] = d["ADXMin"]
    if out["Ingresso"] in ("noise_break", "vwap_pullback"):
        out["Stop"] = "atr"                                # senza un range di riferimento: lo stop è sull'ATR
    return out


def impronta(geni: dict) -> str:
    return hashlib.sha256(json.dumps(normalizza(geni), sort_keys=True).encode()).hexdigest()[:12]


def nome(geni: dict) -> str:
    g = normalizza(geni)
    ing = {"or_breakout": f"ORB{g['ORMin']}", "noise_break": f"NOISE{g['NoiseK']}", "range_stop": "RANGE",
           "vwap_pullback": f"PULL{g['DriftBars']}/{g['DriftPct']}"}[g["Ingresso"]]
    ing += {0: "", 1: "L", -1: "S"}[g["Verso"]]
    filtri = [x for x, on in (("bias", g["FiltroBias"]), (f"adx{g['ADXMin']}", g["FiltroADX"]),
                              ("vwap", g["FiltroVWAP"]), ("skip", g["FiltroBarra"])) if on]
    usc = [f"{g['Stop']}{g['StopK']}"] + ([f"rr{g['TargetRR']}"] if g["TargetRR"] else []) \
        + ([f"vwx{g['UscitaVWAP']}"] if g["UscitaVWAP"] else [])
    return f"{'+'.join([ing] + filtri)} · {' '.join(usc)} · {g['mercato']}{g['tf']}"


def regole(geni: dict) -> str:
    """Il genoma a parole: è il testo della proposta, da cui si scrive la SPEC (così com'è, senza ritocchi)."""
    g = normalizza(geni)
    m = MERCATI[g["mercato"]]
    verso = {0: "long e short", 1: "solo long", -1: "solo short"}[g["Verso"]]
    ing = {
        "or_breakout": f"a mercato sulla barra dopo una chiusura oltre il range dei primi {g['ORMin']} minuti della "
                       "sessione regolare (sopra il massimo: long, sotto il minimo: short)",
        "noise_break": f"a mercato sulla barra dopo una chiusura oltre l'apertura della sessione regolare ± "
                       f"{g['NoiseK']} x l'ATR giornaliero di 15 giorni",
        "range_stop": "con ordini stop sul massimo e sul minimo del range notturno (da mezzanotte all'apertura), "
                      "messi a ogni barra della finestra finché il prezzo è dentro il range; come in MultiCharts, "
                      "sulla barra del fill lo stop protettivo non è ancora attivo e lo stop opposto può girare la "
                      "posizione nella stessa barra",
        "vwap_pullback": f"armato quando la chiusura è sopra (sotto) un VWAP di sessione in salita (discesa) e la "
                         f"variazione delle ultime {g['DriftBars']} barre supera {g['DriftPct']}%; si entra a mercato "
                         f"dopo la prima barra contro (rossa per il long, verde per lo short) entro "
                         f"{g['PullbackBars']} barre",
    }[g["Ingresso"]]
    filtri = []
    if g["FiltroBias"]:
        filtri.append("l'apertura è nel terzo alto del range notturno per il long (>= 0,67), nel terzo basso per lo "
                      "short (<= 0,33)")
    if g["FiltroADX"]:
        filtri.append(f"ADX(14) sulle barre >= {g['ADXMin']}")
    if g["FiltroVWAP"]:
        filtri.append("la chiusura è dal lato giusto del VWAP di sessione")
    if g["FiltroBarra"]:
        filtri.append("la barra del segnale non è più lunga di 2,5 volte la media delle ultime 20")
    stop = (f"{g['StopK']} x " + ("il range di riferimento dell'ingresso" if g["Stop"] == "range"
                                  else "l'ATR giornaliero di 15 giorni") + " dal prezzo d'ingresso")
    target = f"{g['TargetRR']} volte lo stop" if g["TargetRR"] else "nessuno"
    rth = lambda x: f"{x // 100}:{x % 100:02d}"
    return "\n".join([
        f"{g['mercato']} a {g['tf']} minuti, ora di Chicago, sessione regolare {rth(m['rth'][0])}-{rth(m['rth'][1])}; "
        f"{verso}; al massimo {g['MaxTrade']} trade al giorno, uno alla volta.",
        f"Ingresso: {ing}, fra {g['InizioMin']} e {g['FineMin']} minuti dall'apertura.",
        "Filtri: " + ("; ".join(filtri) if filtri else "nessuno") + ".",
        f"Stop: {stop}. Target: {target}."
        + (f" Uscita dopo {g['UscitaVWAP']} chiusure di fila dal lato sbagliato del VWAP." if g["UscitaVWAP"] else "")
        + f" Flat {g['FlatMin']} minuti prima della chiusura della sessione regolare.",
    ])


def parametri(geni: dict) -> dict:
    g = normalizza(geni)
    m = MERCATI[g["mercato"]]
    p = {k: v for k, v in g.items() if k not in ("mercato", "tf")}
    return p | {"RTHOpen": m["rth"][0], "RTHClose": m["rth"][1], "Tick": m["tick"]}


def casuale(rng: random.Random) -> dict:
    return normalizza({k: rng.choice(v) for k, v in SPAZIO.items()})


def incrocio(rng: random.Random, a: dict, b: dict) -> dict:
    a, b = normalizza(a), normalizza(b)
    figlio = {k: (a if rng.random() < 0.5 else b)[k] for k in SPAZIO}
    for k, v in SPAZIO.items():
        if rng.random() < MUTAZIONE:
            figlio[k] = rng.choice(v)
    return normalizza(figlio)


# ---------------------------------------------------------------- i conti, puri

def costo_micro(conn: psycopg.Connection, mercato: str) -> float:
    """Commissione del micro da commissioni_base + slippage del perimetro (andata e ritorno), per 1 micro. Senza
    commissioni_base (nessuna semina) la commissione del mercato."""
    m = MERCATI[mercato]
    cb = impostazioni.ultima(conn, "commissioni_base")
    comm = 2 * slippage.commissione_vera(mercato, m["comm_lato"]) / 10
    if cb is not None:
        comm = slippage.micro_del_programma(cb["corpo"], mercato)[0]
    _, tick_di = simulatore.tick_perimetro(conn)
    return round(comm + 2 * (tick_di(mercato) or 0) * m["tick"] * m["punto"] / 10, 4)


def llr(x: list[float]) -> float:
    if len(x) < 2:
        return 0.0
    sd = st.stdev(x)
    if sd <= 0:
        return 0.0
    return EFFETTO * sum(x) / sd - len(x) * EFFETTO ** 2 / 2


def metriche(dollari: list[tuple[str, float]], al: str | None) -> dict:
    """dollari: (uscita, P&L per micro) in ordine di uscita."""
    x = [d for _, d in dollari]
    vinti, persi = [d for d in x if d > 0], [d for d in x if d <= 0]
    eq = picco = dd = 0.0
    for d in x:
        eq += d
        picco = max(picco, eq)
        dd = max(dd, picco - eq)
    return {"trade": len(x), "vinti_pct": round(100 * len(vinti) / len(x), 1) if x else None,
            "pf": round(sum(vinti) / -sum(persi), 3) if persi and sum(persi) < 0 else None,
            "netto": round(sum(x), 2), "max_dd": round(dd, 2), "llr": round(llr(x), 3),
            "oggi": round(sum(d for q, d in dollari if al and q[:10] == al), 2)}


def stato(m: dict) -> str:
    if m["trade"] < TRADE_MIN:
        return "SEED"
    if m["llr"] >= SOPRA:
        return "CANDIDATE"
    if m["llr"] <= SOTTO:
        return "RETIRED"
    return "WATCH"


# ---------------------------------------------------------------- dal Lab

def _vivi(conn: psycopg.Connection, mercato: str | None = None) -> list[dict]:
    """I genomi non ritirati, più i ritirati con il pin (un pin li tiene in paper)."""
    cols = ("id", "nome", "mercato", "tf", "geni", "generazione", "nato_il", "genitori", "origine")
    rit, pin = _ritirati(conn), _pin(conn)
    righe = conn.execute(f"SELECT {', '.join(cols)} FROM paperlab_genoma ORDER BY generazione, id").fetchall()
    return [g for g in (dict(zip(cols, r)) for r in righe)
            if (mercato is None or g["mercato"] == mercato) and (g["id"] not in rit or g["id"] in pin)]


def _pin(conn) -> set[str]:
    out = set()
    for gid, tipo in conn.execute("SELECT genoma_id, tipo FROM paperlab_segno WHERE tipo IN ('pin','unpin') "
                                  "ORDER BY id"):
        (out.add if tipo == "pin" else out.discard)(gid)
    return out


def _ritirati(conn) -> set[str]:
    return {r[0] for r in conn.execute("SELECT DISTINCT genoma_id FROM paperlab_segno WHERE tipo = 'ritiro'")}


def _ultimi(conn) -> dict[str, dict]:
    """L'ultimo risultato di ogni genoma: metriche, stato, aperti, al."""
    out = {}
    for gid, met, st_, aperti, al in conn.execute(
            "SELECT DISTINCT ON (r.genoma_id) r.genoma_id, r.metriche, r.stato, r.aperti, g.al FROM paperlab_risultato r "
            "JOIN paperlab_giro g ON g.id = r.giro_id ORDER BY r.genoma_id, r.giro_id DESC"):
        out[gid] = {"metriche": met, "stato": st_, "aperti": aperti, "al": al and al.isoformat()}
    return out


def sha_codice() -> dict:
    """Il codice del genoma nell'impronta di ogni giro: se cambia, il passato in paper si rifà e si vede."""
    return {"nome": CODICE.name, "sha256": hashlib.sha256(CODICE.read_bytes()).hexdigest()}


def giro(conn: psycopg.Connection, mercato: str, forza: bool = False) -> dict:
    """I genomi vivi di un mercato in paper, in un processo a parte, dal loro giorno di nascita."""
    from lab import dati_lake, modello
    vivi = _vivi(conn, mercato)
    if not vivi:
        return {"mercato": mercato, "esito": "vuoto"}
    prec = conn.execute("SELECT id, al, impronta FROM paperlab_giro WHERE mercato = %s AND esito = 'ok' "
                        "ORDER BY id DESC LIMIT 1", (mercato,)).fetchone()
    fatti = {r[0] for r in conn.execute("SELECT genoma_id FROM paperlab_risultato WHERE giro_id = %s",
                                        (prec[0],))} if prec else set()
    if not forza and prec and {v["id"] for v in vivi} <= fatti:
        try:
            ora = dati_lake.prepara(mercato)
        except dati_lake.ErroreDati as e:
            return {"mercato": mercato, "esito": "saltato", "motivo": f"dati: {e}"}
        if modello._firma(ora + [sha_codice()]) == modello._firma(prec[2]):
            return {"mercato": mercato, "esito": "uguale", "giro_id": prec[0]}
    m = MERCATI[mercato]
    req = {"tipo": "paperlab", "codice": CODICE.read_text(), "parametri": {}, "nome": f"paperlab_{mercato}",
           "motore": {"classe": "Genoma", "simbolo": mercato, "tf": [15], "punto": m["punto"],
                      "comm_lato": m["comm_lato"], "riscaldamento": RISCALDAMENTO, "tick": m["tick"]},
           "genomi": [{"id": v["id"], "tf": v["tf"], "parametri": parametri(v["geni"]), "dal": v["nato_il"].isoformat()}
                      for v in vivi],
           "memoria_max": run.MEMORIA_MAX}
    ris, imp, _ = run.in_processo(req, mercato, f"paperlab_{mercato}_", timeout=run.TIMEOUT_GRIGLIA_S)
    imp = (imp or []) + [sha_codice()]
    commit = run._commit_motore()
    with conn.transaction():
        if not ris.get("ok"):
            (gid,) = conn.execute("INSERT INTO paperlab_giro (mercato, impronta, commit_motore, esito, errore) "
                                  "VALUES (%s,%s,%s,'errore',%s) RETURNING id",
                                  (mercato, json.dumps(imp), commit, str(ris.get("errore"))[:4000])).fetchone()
            return {"mercato": mercato, "esito": "errore", "giro_id": gid, "motivo": ris.get("errore")}
        al = ris["al"]
        (gid,) = conn.execute("INSERT INTO paperlab_giro (mercato, al, impronta, commit_motore, esito) "
                              "VALUES (%s,%s,%s,%s,'ok') RETURNING id", (mercato, al, json.dumps(imp), commit)).fetchone()
        costo = costo_micro(conn, mercato)
        for v in vivi:
            r = ris["genomi"].get(v["id"], {"trade": [], "aperti": []})
            dollari = [(t["t_out"], t["punti"] * m["punto"] / 10 - costo) for t in r["trade"]]
            met = metriche(dollari, al) | {"costo_micro": costo}
            conn.execute("INSERT INTO paperlab_risultato (giro_id, genoma_id, trade, aperti, metriche, stato) "
                         "VALUES (%s,%s,%s,%s,%s,%s)", (gid, v["id"], json.dumps(r["trade"]), json.dumps(r["aperti"]),
                                                        json.dumps(met), stato(met)))
    return {"mercato": mercato, "esito": "ok", "giro_id": gid, "al": al, "genomi": len(vivi)}


def _ultimo_giorno(conn) -> dt.date | None:
    r = conn.execute("SELECT max(al) FROM paperlab_giro WHERE esito = 'ok'").fetchone()
    return r[0] if r else None


def _scrivi_genoma(conn, geni, gen, nato, genitori, origine):
    gid = impronta(geni)
    g = normalizza(geni)
    conn.execute("INSERT INTO paperlab_genoma (id, nome, mercato, tf, geni, generazione, nato_il, genitori, origine) "
                 "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                 (gid, nome(g), g["mercato"], g["tf"], json.dumps(g), gen, nato, json.dumps(genitori), origine))
    return gid


def provati(conn) -> int:
    return conn.execute("SELECT count(*) FROM paperlab_genoma").fetchone()[0]


def evolvi(conn: psycopg.Connection, autore: str, per_giorno: dt.date | None = None, solo_se_nuovo: bool = False) -> dict | None:
    """Una generazione: ritiri e nascite. La generazione 0 sono i semi più genomi a caso. solo_se_nuovo (il thread):
    solo se per_giorno è dopo l'ultima generazione, controllato sotto il blocco (EVOLVE nello stesso momento)."""
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (BLOCCO + 1,))
        if solo_se_nuovo:
            (per,) = conn.execute("SELECT max(per_giorno) FROM paperlab_generazione").fetchone()
            if per is not None and (per_giorno is None or per_giorno <= per):
                return None
        (ultima,) = conn.execute("SELECT max(n) FROM paperlab_generazione").fetchone()
        n = 0 if ultima is None else ultima + 1
        per_giorno = per_giorno or _ultimo_giorno(conn) or (dt.date.today() - dt.timedelta(days=1))
        nato = per_giorno + dt.timedelta(days=1)
        rng = random.Random(SEME + n)
        visti = {r[0] for r in conn.execute("SELECT id FROM paperlab_genoma")}
        pin, ultimi = _pin(conn), _ultimi(conn)
        ritirati = []
        rit_ = _ritirati(conn)
        vivi = [v for v in _vivi(conn) if v["id"] not in rit_]
        for v in vivi:
            u = ultimi.get(v["id"])
            if v["id"] in pin:
                continue
            feriali = sum(1 for k in range((per_giorno - v["nato_il"]).days + 1)
                          if (v["nato_il"] + dt.timedelta(days=k)).weekday() < 5)
            if u and u["stato"] == "RETIRED":
                ritirati.append((v["id"], "test: LLR sotto la soglia"))
            elif feriali > ETA_MAX and (not u or u["stato"] in ("SEED", "WATCH")):
                ritirati.append((v["id"], f"età: oltre {ETA_MAX} feriali senza esito"))
        fuori = {i for i, _ in ritirati}
        restano = [v for v in vivi if v["id"] not in fuori]
        if len(restano) > POPOLAZIONE:                   # posti: i peggiori per LLR, fra chi ha abbastanza trade
            ordinati = sorted((v for v in restano if v["id"] not in pin and ultimi.get(v["id"])
                               and ultimi[v["id"]]["metriche"]["trade"] >= TRADE_MIN),
                              key=lambda v: ultimi[v["id"]]["metriche"]["llr"])
            for v in ordinati[:len(restano) - POPOLAZIONE]:
                ritirati.append((v["id"], "posto: LLR fra i più bassi"))
            fuori = {i for i, _ in ritirati}
            restano = [v for v in vivi if v["id"] not in fuori]
        nati = []

        def nasce(geni, genitori, origine):
            gid = impronta(geni)
            if gid in visti:
                return False
            visti.add(gid)
            _scrivi_genoma(conn, geni, n, nato, genitori, origine)
            nati.append(gid)
            return True

        if n == 0:
            for s in SEMI:
                nasce(s, [], "seme")
        posti = max(0, POPOLAZIONE - len(restano) - len(nati))
        obiettivo = len(nati) + posti
        genitori = [v for v in restano if ultimi.get(v["id"]) and ultimi[v["id"]]["metriche"]["trade"] >= TRADE_MIN]
        da_incrocio = 0 if len(genitori) < 2 else round(posti * (1 - QUOTA_NUOVI))

        def torneo():
            gara = rng.sample(genitori, min(TORNEO, len(genitori)))
            return max(gara, key=lambda v: ultimi[v["id"]]["metriche"]["llr"])

        tentativi = 0
        while len(nati) < obiettivo and tentativi < 50 * POPOLAZIONE:
            tentativi += 1
            if da_incrocio > 0:
                a, b = torneo(), torneo()
                if a["id"] != b["id"] and nasce(incrocio(rng, a["geni"], b["geni"]), [a["id"], b["id"]], "incrocio"):
                    da_incrocio -= 1
                continue
            nasce(casuale(rng), [], "nuovo")
        for gid, motivo in ritirati:
            conn.execute("INSERT INTO paperlab_segno (genoma_id, tipo, nota, autore) VALUES (%s,'ritiro',%s,%s)",
                         (gid, motivo, autore))
        conn.execute("INSERT INTO paperlab_generazione (n, per_giorno, nati, ritirati, autore) VALUES (%s,%s,%s,%s,%s)",
                     (n, per_giorno, json.dumps(nati), json.dumps([{"id": i, "motivo": m} for i, m in ritirati]),
                      autore))
        tot = provati(conn)
        catena.aggiungi(conn, "paperlab", "generazione", {"n": n, "per_giorno": per_giorno.isoformat(),
                                                         "nati": nati, "ritirati": [i for i, _ in ritirati],
                                                         "genomi_provati": tot, "autore": autore})
    return {"generazione": n, "per_giorno": per_giorno.isoformat(), "nati": len(nati), "ritirati": len(ritirati),
            "genomi_provati": tot}


def aggiorna(conn: psycopg.Connection, forza: bool = False) -> dict:
    """Il giro di ogni mercato con genomi vivi e, se c'è un giorno di dati nuovo, una generazione."""
    (preso,) = conn.execute("SELECT pg_try_advisory_lock(%s)", (BLOCCO,)).fetchone()
    if not preso:
        return {"esito": "occupato"}
    try:
        if conn.execute("SELECT count(*) FROM paperlab_generazione").fetchone()[0] == 0:
            evolvi(conn, "lab", solo_se_nuovo=True)  # la generazione 0: in paper dal giorno dopo l'ultimo completo
        giri = [giro(conn, m, forza) for m in MERCATI]
        ultimo = _ultimo_giorno(conn)
        gen = evolvi(conn, "lab", ultimo, solo_se_nuovo=True) if ultimo else None
        return {"giri": giri, "generazione": gen}
    finally:
        conn.execute("SELECT pg_advisory_unlock(%s)", (BLOCCO,))


def ciclo(pool, ferma: threading.Event, ogni_s: float = OGNI_S) -> None:
    while not ferma.is_set():
        ora = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
        try:
            with pool.connection() as c:
                _ULTIMO.update(ts=ora, esito=aggiorna(c), errore=None)
        except Exception as e:                       # un errore non ferma il Lab: si riprova al giro dopo
            log.warning("paperlab: %s", e)
            _ULTIMO.update(ts=ora, errore=f"{type(e).__name__}: {e}")
        ferma.wait(ogni_s)


# ---------------------------------------------------------------- le mani di Mario

def _genoma(conn, gid: str) -> dict:
    r = conn.execute("SELECT id, nome, mercato, tf, geni, generazione, nato_il FROM paperlab_genoma WHERE id = %s",
                     (gid,)).fetchone()
    if r is None:
        raise strategie.NonTrovata(f"genoma {gid!r}")
    return dict(zip(("id", "nome", "mercato", "tf", "geni", "generazione", "nato_il"), r))


def segna(conn: psycopg.Connection, gid: str, tipo: str, nota: str | None, autore: str) -> dict:
    """pin, unpin o ritiro a mano."""
    _genoma(conn, gid)
    if tipo not in ("pin", "unpin", "ritiro"):
        raise Rifiutata("pin, unpin o ritiro")
    if tipo == "ritiro" and gid in _ritirati(conn):
        raise strategie.Doppione(f"{gid} è già ritirato")
    if tipo == "pin" and gid in _pin(conn):
        raise strategie.Doppione(f"{gid} ha già il pin")
    if tipo == "unpin" and gid not in _pin(conn):
        raise Rifiutata(f"{gid} non ha il pin")
    (sid,) = conn.execute("INSERT INTO paperlab_segno (genoma_id, tipo, nota, autore) VALUES (%s,%s,%s,%s) RETURNING id",
                          (gid, tipo, nota, autore)).fetchone()
    return {"id": sid, "genoma": gid, "tipo": tipo}


def proponi(conn: psycopg.Connection, gid: str, nota: str | None, autore: str) -> dict:
    """La proposta di un CANDIDATE: le regole a parole, i genomi provati, la finestra del paper. Non crea niente."""
    g = _genoma(conn, gid)
    u = _ultimi(conn).get(gid)
    if not u or u["stato"] != "CANDIDATE":
        raise Rifiutata(f"{gid}: si propone solo un CANDIDATE (oggi {u and u['stato']})")
    tot = provati(conn)
    dati = {"regole": regole(g["geni"]), "geni": g["geni"], "genomi_provati": tot, "codice": sha_codice(),
            "falsi_attesi": round(ALFA * tot, 1), "paper_dal": g["nato_il"].isoformat(), "paper_al": u["al"],
            "trade": u["metriche"]["trade"], "llr": u["metriche"]["llr"]}
    with conn.transaction():
        (sid,) = conn.execute("INSERT INTO paperlab_segno (genoma_id, tipo, nota, dati, autore) VALUES "
                              "(%s,'proposta',%s,%s,%s) RETURNING id", (gid, nota, json.dumps(dati), autore)).fetchone()
        catena.aggiungi(conn, "paperlab", "proposta", {"proposta_id": sid, "genoma": gid, "genomi_provati": tot,
                                                      "paper_dal": dati["paper_dal"], "paper_al": dati["paper_al"],
                                                      "autore": autore})
    return {"id": sid, "genoma": gid, **dati}


def collega(conn: psycopg.Connection, proposta_id: int, slug: str, autore: str) -> dict:
    """L'idea nata da una proposta: sulla sua catena il numero di genomi provati, che entra nel k della famiglia, e la
    finestra del paper (lo s1 degli ultimi 100 giorni la sovrappone: va detto)."""
    r = conn.execute("SELECT genoma_id, dati FROM paperlab_segno WHERE id = %s AND tipo = 'proposta'",
                     (proposta_id,)).fetchone()
    if r is None:
        raise strategie.NonTrovata(f"proposta {proposta_id}")
    s = strategie.strategia(conn, slug)
    if conn.execute("SELECT 1 FROM evento WHERE kind = 'paperlab' AND idea = %s", (slug,)).fetchone():
        raise strategie.Doppione(f"{slug} è già collegata a una proposta del Paperlab")
    corpo = {"idea": slug, "proposta_id": proposta_id, "genoma": r[0], "genomi_provati": r[1]["genomi_provati"],
             "paper_dal": r[1]["paper_dal"], "paper_al": r[1]["paper_al"], "autore": autore}
    return catena.aggiungi(conn, s["catena"], "paperlab", corpo)


def elenco(conn: psycopg.Connection, con_ritirati: bool = False) -> dict:
    ultimi, pin, rit = _ultimi(conn), _pin(conn), _ritirati(conn)
    proposte = {r[0]: r[1] for r in conn.execute("SELECT genoma_id, max(id) FROM paperlab_segno WHERE tipo = 'proposta' "
                                                 "GROUP BY genoma_id")}
    righe = conn.execute("SELECT id, nome, mercato, tf, generazione, nato_il, origine, genitori FROM paperlab_genoma "
                         "ORDER BY generazione DESC, id").fetchall()
    genomi = []
    for gid, nm, mer, tf, gen, nato, orig, gen_ in righe:
        if gid in rit and gid not in pin and not con_ritirati:
            continue
        u = ultimi.get(gid) or {}
        genomi.append({"id": gid, "nome": nm, "mercato": mer, "tf": tf, "generazione": gen, "nato_il": nato.isoformat(),
                       "origine": orig, "genitori": gen_, "stato": "RETIRED" if gid in rit else u.get("stato", "SEED"),
                       "pinned": gid in pin, "metriche": u.get("metriche"), "aperti": u.get("aperti") or [],
                       "proposta": proposte.get(gid)})
    gen = conn.execute("SELECT n, per_giorno, creata_il, autore FROM paperlab_generazione ORDER BY n DESC LIMIT 1").fetchone()
    giri = conn.execute("SELECT DISTINCT ON (mercato) mercato, al, esito, errore, creato_il FROM paperlab_giro "
                        "ORDER BY mercato, id DESC").fetchall()
    buoni = dict(conn.execute("SELECT mercato, max(al) FROM paperlab_giro WHERE esito = 'ok' GROUP BY mercato"))
    vivi = [g for g in genomi if g["stato"] != "RETIRED" or g["pinned"]]
    tot = provati(conn)
    return {"generazione": gen and {"n": gen[0], "per_giorno": gen[1].isoformat(), "il": gen[2].isoformat(),
                                    "autore": gen[3]},
            "giri": [{"mercato": g[0], "al": g[1] and g[1].isoformat(), "esito": g[2], "errore": g[3],
                      "il": g[4].isoformat(),
                      # con l'ultimo giro in errore conta l'ultimo buono: i numeri mostrati sono i suoi
                      "dati_al": (g[1] or buoni.get(g[0])) and (g[1] or buoni.get(g[0])).isoformat(),
                      "vecchio": freschezza.vecchi(g[0], g[1] or buoni.get(g[0]))} for g in giri],
            "oggi": round(sum((g["metriche"] or {}).get("oggi", 0) for g in vivi), 2),
            "netto": round(sum((g["metriche"] or {}).get("netto", 0) for g in genomi), 2),
            "trade": sum((g["metriche"] or {}).get("trade", 0) for g in genomi),
            "genomi_provati": tot, "falsi_attesi": round(ALFA * tot, 1),
            "soglie": {"sopra": round(SOPRA, 3), "sotto": round(SOTTO, 3), "trade_min": TRADE_MIN, "alfa": ALFA,
                       "beta": BETA, "effetto": EFFETTO, "popolazione": POPOLAZIONE},
            "thread": _ULTIMO, "genomi": genomi}


def dettaglio(conn: psycopg.Connection, gid: str) -> dict:
    g = _genoma(conn, gid)
    r = conn.execute("SELECT r.trade, r.aperti, r.metriche, r.stato, gi.al FROM paperlab_risultato r JOIN paperlab_giro gi "
                     "ON gi.id = r.giro_id WHERE r.genoma_id = %s ORDER BY r.giro_id DESC LIMIT 1", (gid,)).fetchone()
    segni = [dict(zip(("id", "tipo", "nota", "dati", "autore", "il"), (s[0], s[1], s[2], s[3], s[4], s[5].isoformat())))
             for s in conn.execute("SELECT id, tipo, nota, dati, autore, creato_il FROM paperlab_segno WHERE genoma_id = %s "
                                   "ORDER BY id", (gid,))]
    return g | {"nato_il": g["nato_il"].isoformat(), "regole": regole(g["geni"]), "segni": segni,
                "trade": r[0] if r else [], "aperti": r[1] if r else [], "metriche": r[2] if r else None,
                "stato": r[3] if r else "SEED", "al": r[4].isoformat() if r and r[4] else None}


def main(argv: list[str] | None = None) -> None:
    import argparse
    ap = argparse.ArgumentParser(prog="lab.paperlab", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--forza", action="store_true", help="rifà i giri anche se i dati non sono cambiati")
    a = ap.parse_args(argv)
    from lab import db
    with db.connetti() as c:
        print(json.dumps(aggiorna(c, a.forza), ensure_ascii=False, default=str, indent=1))


if __name__ == "__main__":
    main()
