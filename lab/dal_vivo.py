"""Il dal vivo contro il backtest (fase 3 del piano del live, decisione f del 09/12/2026).

Per ogni strategia del book di ogni prop (dal 17/12/2026 ogni prop ha il suo book), i trade del modello in avanti (lab/modello.py) contro i percorsi ricampionati
del suo OOS, lo stesso della prova d'ingresso (ingressi._oos_e_is):

- **Base comune, per 1 micro:** i costi della prop del book e lo slippage del perimetro, come il simulatore
  (simulatore._costi). Fuori dai book (panchina): i costi di `commissioni_base`. OOS di MultiCharts: (profitto per contratto + i costi che il report ha già) / 10 − costo del micro.
  Modello: punti × valore del punto / 10 − costo del micro (con la commissione in percentuale, anche la % sui due prezzi del trade).
- **Ultimi N trade** (10, 20, 30, 50, 100, solo se ci sono): la somma dal vivo contro le somme di N trade consecutivi
  dei percorsi (blocchi di `blocco_trade` trade consecutivi dell'OOS), con il 5°, la mediana, il 95° e il percentile.
- **Drawdown:** quello attuale dall'ultimo massimo (si rientra quando recupera) contro il drawdown massimo dei
  percorsi lunghi quanto il dal vivo: le linee di avviso e critica e il suo percentile.
- **Quanto spesso una strategia sana sta in avviso o in critica:** sugli stessi percorsi, la quota dei passi (dopo il
  rodaggio) che finirebbero in avviso o in critica con le soglie di oggi. Un avviso non è per forza un problema.
- **Il ventaglio giorno per giorno:** percorsi di `blocco_sessioni` sessioni dell'OOS, su tutti i giorni feriali
  (anche senza trade), lunghi quanto i feriali dal vivo; 5°, 25°, mediana, 75° e 95°, e il modello.
- **Il riquadro:** trade, % vinti, media per trade, profit factor e drawdown peggiore, dal vivo e nell'OOS.
- **Lo stato** (decisione f): rodaggio, buona, avviso o critica, con le soglie `stati` della destinazione nel
  perimetro. Senza soglie scritte il Lab dà i numeri e nessuno stato. Il Lab propone, Mario decide.

I percorsi hanno un seme fisso (modello, giro, perimetro, book): lo stesso giro dà sempre gli stessi numeri.
Tabella: lab/migrazioni/018_dal_vivo.sql. Si calcola dopo ogni giro del modello, e quando cambiano perimetro o book.

**In avanti contro il backtest, anche fuori dal book** (15/12/2026): lo stesso confronto si calcola per ogni modello di
panchina (strategie e idee) che ha un OOS di riferimento, cioè quello che `ingressi._oos_e_is` dà per il book:
giudicato valido nel Lab, o il rappresentativo dello storico. Senza OOS non c'è confronto (niente riga, e il desk mette
un trattino). Base comune, soglie e percorsi sono quelli del book, ma i costi sono quelli di `commissioni_base` e le soglie
`stati` della prop, che sono percentili dell'OOS della strategia stessa, quindi non dipendono dalla strategia. Le righe
fuori dal book stanno nella stessa tabella (destinazione 'prop', colonna `prop` vuota, in `book_versione` la versione
di commissioni_base) ma `elenco` e `_attuali`, che leggono solo i book e alimentano i conti, non le vedono. I genomi del Paperlab non hanno OOS: nessun confronto.
"""
from __future__ import annotations

import bisect
import datetime as dt
import hashlib
import json
import logging
import random
from collections import defaultdict

import psycopg

from lab import impostazioni, ingressi, modello, simulatore, slippage, strategie

log = logging.getLogger("lab.dal_vivo")
FINESTRE = (10, 20, 30, 50, 100)
PERCORSI_FINESTRE = 10_000
PERCORSI_DRAWDOWN = 4_000
PERCORSI_VENTAGLIO = 2_000
# i blocchi della decisione f: servono ai numeri anche quando il perimetro non ha ancora le soglie
BLOCCO_TRADE, BLOCCO_SESSIONI = 5, 5
QUANTILI_VENTAGLIO = (5, 25, 50, 75, 95)


class SenzaBase(Exception):
    """Manca qualcosa per il confronto (OOS, costi della prop o commissioni_base)."""


# ------------------------------------------------------------------ statistica

def quantile(ordinati: list[float], q: float) -> float:
    """q in 0-100, interpolazione lineare (come numpy di default)."""
    if not ordinati:
        raise ValueError("nessun valore")
    x = (len(ordinati) - 1) * q / 100.0
    i = int(x)
    if i + 1 >= len(ordinati):
        return ordinati[-1]
    return ordinati[i] + (ordinati[i + 1] - ordinati[i]) * (x - i)


def percentile_di(ordinati: list[float], x: float) -> float:
    """La quota (in %) dei valori ricampionati <= x."""
    return 100.0 * bisect.bisect_right(ordinati, x) / len(ordinati)


def percorso(rnd: random.Random, seq: list[float], n: int, blocco: int) -> list[float]:
    """n valori fatti di blocchi consecutivi di `seq` (inizio a caso): tiene le serie di perdite."""
    m = len(seq)
    b = max(1, min(blocco, m))
    out: list[float] = []
    while len(out) < n:
        i = rnd.randrange(m - b + 1)
        out.extend(seq[i:i + b])
    return out[:n]


def drawdown(seq: list[float]) -> tuple[float, float]:
    """(drawdown massimo, drawdown attuale dall'ultimo massimo), in positivo; il massimo parte da 0."""
    cum = picco = mx = 0.0
    for x in seq:
        cum += x
        picco = max(picco, cum)
        mx = max(mx, picco - cum)
    return mx, picco - cum


def riepilogo(seq: list[float]) -> dict:
    vinti = [x for x in seq if x > 0]
    persi = [x for x in seq if x < 0]
    return {"trade": len(seq), "vinti_pct": round(100 * len(vinti) / len(seq), 1) if seq else None,
            "media": round(sum(seq) / len(seq), 2) if seq else None, "netto": round(sum(seq), 2),
            "pf": round(sum(vinti) / -sum(persi), 2) if persi else None,
            "dd_peggiore": round(drawdown(seq)[0], 2)}


def _seme(*parti) -> int:
    return int(hashlib.sha256("-".join(map(str, parti)).encode()).hexdigest()[:16], 16)


def _feriali(dal: dt.date, al: dt.date) -> list[dt.date]:
    out, d = [], dal
    while d <= al:
        if d.weekday() < 5:
            out.append(d)
        d += dt.timedelta(days=1)
    return out


def _per_giorno(trade: list[tuple[str, float]], giorni: list[dt.date]) -> list[float]:
    somma: dict[str, float] = defaultdict(float)
    for t_out, x in trade:
        somma[t_out[:10]] += x
    return [somma.get(g.isoformat(), 0.0) for g in giorni]


# ------------------------------------------------------------------ il calcolo

def confronta(vivo: list[tuple[str, float]], oos: list[tuple[str, float]], giorni_vivo: list[dt.date],
              giorni_oos: list[dt.date], soglie: dict | None, seme: int) -> dict:
    """I numeri e lo stato. vivo e oos: [(uscita ISO, dollari per micro)] in ordine di uscita."""
    rnd = random.Random(seme)
    v = [x for _, x in vivo]
    o = [x for _, x in oos]
    if len(o) < 2:
        raise SenzaBase("l'OOS ha meno di 2 trade")
    bt = soglie["blocco_trade"] if soglie else BLOCCO_TRADE
    bs = soglie["blocco_sessioni"] if soglie else BLOCCO_SESSIONI
    n = len(v)
    out: dict = {"trade": n, "riepilogo": {"vivo": riepilogo(v), "oos": riepilogo(o)},
                 "blocco_trade": bt, "blocco_sessioni": bs, "soglie": soglie}

    # gli ultimi N trade
    fin = sorted({f for f in FINESTRE if f <= n} | ({soglie["finestra_trade"]} if soglie else set()))
    somme: dict[int, list[float]] = {f: [] for f in fin}
    if fin:
        for _ in range(PERCORSI_FINESTRE):
            p = percorso(rnd, o, fin[-1], bt)
            acc, j = 0.0, 0
            for i, x in enumerate(p, 1):
                acc += x
                if i == fin[j]:
                    somme[fin[j]].append(acc)
                    j += 1
                    if j == len(fin):
                        break
        for f in fin:
            somme[f].sort()
    out["finestre"] = [{"n": f, "vivo": round(sum(v[-f:]), 2), "p5": round(quantile(somme[f], 5), 2),
                        "mediana": round(quantile(somme[f], 50), 2), "p95": round(quantile(somme[f], 95), 2),
                        "percentile": round(percentile_di(somme[f], sum(v[-f:])), 1)}
                       for f in fin if f <= n]

    # il drawdown: attuale contro il massimo dei percorsi lunghi quanto il dal vivo
    dd_max, dd_ora = drawdown(v)
    out["drawdown"] = {"attuale": round(dd_ora, 2), "massimo": round(dd_max, 2)}
    if n:
        percorsi = [percorso(rnd, o, n, bt) for _ in range(PERCORSI_DRAWDOWN)]
        massimi = sorted(drawdown(p)[0] for p in percorsi)
        d = out["drawdown"]
        d.update(percentile=round(percentile_di(massimi, dd_ora), 1), p95=round(quantile(massimi, 95), 2),
                 p99=round(quantile(massimi, 99), 2))
        if soglie:
            d["linea_avviso"] = round(quantile(massimi, soglie["drawdown_avviso_percentile"]), 2)
            d["linea_critica"] = round(quantile(massimi, soglie["drawdown_critico_percentile"]), 2)

    # lo stato e quanto spesso una strategia sana sarebbe in avviso o in critica
    out["stato"] = None
    if soglie:
        w = soglie["finestra_trade"]
        q_avv, q_cri = quantile(somme[w], soglie["avviso_percentile"]), quantile(somme[w], soglie["critico_percentile"])
        out["finestra"] = {"n": w, "soglia_avviso": round(q_avv, 2), "soglia_critica": round(q_cri, 2)}
        if n < soglie["rodaggio_trade"]:
            out["stato"] = "rodaggio"
        else:
            ultimi = sum(v[-w:])
            d = out["drawdown"]
            if ultimi < q_cri or dd_ora > d["linea_critica"]:
                out["stato"] = "critica"
            elif ultimi < q_avv or dd_ora > d["linea_avviso"]:
                out["stato"] = "avviso"
            else:
                out["stato"] = "buona"
            avv = cri = passi = 0
            for p in percorsi:
                cum = picco = s = 0.0
                for k, x in enumerate(p, 1):
                    cum += x
                    s += x - (p[k - 1 - w] if k > w else 0.0)      # la somma degli ultimi w trade
                    picco = max(picco, cum)
                    if k < soglie["rodaggio_trade"]:
                        continue
                    dd = picco - cum
                    passi += 1
                    if s < q_cri or dd > d["linea_critica"]:
                        cri += 1
                    elif s < q_avv or dd > d["linea_avviso"]:
                        avv += 1
            if passi:
                out["sana"] = {"avviso_pct": round(100 * avv / passi, 1), "critica_pct": round(100 * cri / passi, 1)}

    # il ventaglio giorno per giorno, su tutti i feriali
    gv, go = _per_giorno(vivo, giorni_vivo), _per_giorno(oos, giorni_oos)
    if gv and len(go) >= 2:
        curve = []
        for _ in range(PERCORSI_VENTAGLIO):
            acc, c = 0.0, []
            for x in percorso(rnd, go, len(gv), bs):
                acc += x
                c.append(acc)
            curve.append(c)
        q = {k: [] for k in QUANTILI_VENTAGLIO}
        for i in range(len(gv)):
            col = sorted(c[i] for c in curve)
            for k in QUANTILI_VENTAGLIO:
                q[k].append(round(quantile(col, k), 2))
        mod, acc = [], 0.0
        for x in gv:
            acc += x
            mod.append(round(acc, 2))
        ultimi = sorted(c[-1] for c in curve)
        out["ventaglio"] = {"giorni": [g.isoformat() for g in giorni_vivo], "modello": mod,
                            **{f"p{k}": q[k] for k in QUANTILI_VENTAGLIO},
                            "percentile": round(percentile_di(ultimi, mod[-1]), 1)}
    return out


# ------------------------------------------------------------------ i dati dal Lab

def base(conn: psycopg.Connection, slug: str, prop: dict, tick_di) -> dict:
    """L'OOS di riferimento della versione, per 1 micro della prop, e il costo del micro per il modello."""
    oos_id, _ = ingressi._oos_e_is(conn, slug)
    if oos_id is None:
        raise SenzaBase(f"{slug}: nessun OOS di riferimento")
    rep = strategie.report(conn, oos_id)
    sim = slippage.simbolo(rep["settings"])
    c_rep, c_mic, avviso, _ = simulatore._costi(rep["settings"], prop, tick_di(sim))
    tr = sorted((t for t in rep["trade"] if t["t_out"]), key=lambda t: t["t_out"])
    oos = [(t["t_out"], ((t["profitto"] / (t["qta"] or 1) + c_rep) / 10 - c_mic) * slippage.peso(rep["settings"], t["qta"]))
           for t in tr]               # taglia variabile: il trade pesa la sua quantità
    giorni = _feriali(dt.date.fromisoformat(tr[0]["t_in"][:10]), dt.date.fromisoformat(tr[-1]["t_out"][:10]))
    pct = slippage.percentuale(rep["settings"])
    costo_micro = c_mic
    if pct is not None and tr:                # il costo mostrato: la media sui trade dell'OOS, percentuale compresa
        punto = slippage._punto(rep["settings"])
        costo_micro = round(c_mic + sum(slippage.commissione_percentuale(pct, t, punto) for t in tr) / len(tr) / 10, 4)
    return {"report_id": oos_id, "nome_file": rep["nome_file"], "fonte": rep["fonte"], "oos": oos, "pct": pct,
            "costo_fisso": c_mic,
            "variabile": slippage.taglia_variabile(rep["settings"]),
            "giorni_oos": giorni, "costo_micro": costo_micro, "avviso": avviso}


def _vivo(tr: list[dict], punto: float, costo_micro: float, variabile: bool = False,
          pct: float | None = None) -> list[tuple[str, float]]:
    """I trade del modello per 1 micro. Come il base: per contratto, e con la taglia variabile (BTC) il trade pesa la
    sua quantità, così il dal vivo e l'OOS di riferimento sono nelle stesse unità. pct: la commissione in % per lato
    del report di riferimento; i punti del modello sono lordi, quindi si toglie dai prezzi di ogni trade."""
    c = [costo_micro + (slippage.commissione_percentuale(pct, t, punto) / 10 if pct is not None else 0.0) for t in tr]
    return [(t["t_out"], (t["punti"] / (t["qta"] or 1) * punto / 10 - x) * ((t["qta"] or 1) if variabile else 1))
            for t, x in zip(tr, c)]


def _attuali(conn: psycopg.Connection) -> list[tuple[str, dict, int, dict]]:
    """[(prop, voce, modello_id, ultimo giro buono)] delle strategie nel book in vigore di ogni prop. Il modello è uno
    per strategia (copre tutti i book): la voce dice da quando la strategia sta nel book di quella prop."""
    out = []
    aperti = {v["slug"]: v["dal"] for v in modello.voci(conn) if v["fino"] is None}
    for prop, vs in modello.voci_per_prop(conn).items():
        for v in vs:
            if v["fino"] is not None or v["slug"] not in aperti:
                continue
            r = conn.execute("SELECT id FROM modello WHERE slug = %s AND dal = %s AND tipo = 'book' "
                             "ORDER BY codice_versione DESC LIMIT 1",
                             (v["slug"], aperti[v["slug"]])).fetchone()
            if r is None:
                continue
            g = modello._ultimo_giro(conn, r[0], solo_buoni=True)
            if g and g["al"]:
                out.append((prop, v, r[0], g))
    return out


def _in_panchina(conn: psycopg.Connection) -> list[tuple[dict, int, dict]]:
    """[(voce, modello_id, ultimo giro buono)] dei modelli di panchina (strategie e idee, uno per slug: il più nuovo)."""
    out = []
    for mid, slug, dal in conn.execute(
            "SELECT DISTINCT ON (slug) id, slug, dal FROM modello WHERE tipo = 'panchina' "
            "ORDER BY slug, dal DESC, codice_versione DESC, id DESC").fetchall():
        g = modello._ultimo_giro(conn, mid, solo_buoni=True)
        if g and g["al"]:
            out.append(({"slug": slug, "dal": dal.isoformat(), "fino": None}, mid, g))
    return out


def _costi_di(conn: psycopg.Connection, prop: str) -> tuple[dict, str]:
    """(i costi del micro, da dove vengono). Dentro un book: quelli della prop del book (prop_eval). Fuori da un
    book (prop ''): commissioni_base."""
    if prop:
        p = (impostazioni.ultima(conn, "prop_eval") or {}).get("corpo", {}).get("programmi", {}).get(prop)
        if p is None:
            raise SenzaBase(f"la prop del book {prop!r} non è in prop_eval")
        return p, f"la prop {prop}"
    cb = impostazioni.ultima(conn, "commissioni_base")
    if cb is None:
        raise SenzaBase("mancano le commissioni_base (impostazione): lancia lab.semina")
    return cb["corpo"], "commissioni_base"


def calcola(conn: psycopg.Connection, voce: dict, mid: int, giro: dict, per: dict, prop: str,
            versione: int, bk: dict | None = None) -> dict:
    """Il confronto di una strategia. prop: la prop del book che la contiene ('' fuori dai book); versione: quella del
    book di quella prop, o di commissioni_base fuori dai book. bk: il corpo del book (per i micro)."""
    costi, _da = _costi_di(conn, prop)
    pm = impostazioni.modello(conn, "perimetro", per["versione"])
    b = base(conn, voce["slug"], costi, pm.slippage)
    punto = conn.execute("SELECT motore->>'punto' FROM modello WHERE id = %s", (mid,)).fetchone()[0]
    # il modello di una strategia in due book parte dal primo: il dal vivo di una prop conta da quando è nel suo
    tr = sorted((t for t in modello.trade(conn, giro["id"]) if t["t_out"][:10] >= voce["dal"]),
                key=lambda t: t["t_out"])
    vivo = _vivo(tr, float(punto), b["costo_fisso"], b.get("variabile", False), b.get("pct"))
    st = (per["corpo"]["destinazioni"].get("prop") or {}).get("stati")
    giorni = _feriali(dt.date.fromisoformat(voce["dal"]), dt.date.fromisoformat(giro["al"]))
    # il seme non ha la prop: lo stesso giro e la stessa versione danno gli stessi percorsi, come prima dei book per prop
    out = confronta(vivo, b["oos"], giorni, b["giorni_oos"], st, _seme(mid, giro["id"], per["versione"], versione))
    out.update(slug=voce["slug"], dal=voce["dal"], al=giro["al"], oos={k: b[k] for k in (
        "report_id", "nome_file", "fonte", "costo_micro", "avviso")}, prop=prop,
        costi_da=_da, micro_nel_book=next((x["micro"] for x in (bk or {}).get("strategie", [])
                                           if x["slug"] == voce["slug"]), None))
    return out


def aggiorna(conn: psycopg.Connection) -> list[dict]:
    """Gli stati mancanti per (giro, perimetro, prop, versione del book) delle strategie nel book di ogni prop; fuori dai
    book (panchina), per (giro, perimetro, versione di commissioni_base)."""
    per = impostazioni.ultima(conn, "perimetro")
    if per is None:
        return []
    libri = impostazioni.libri(conn)
    cb = impostazioni.ultima(conn, "commissioni_base")
    lavori = [(prop, libri[prop]["versione"], libri[prop]["corpo"], x, False) for prop, *x in _attuali(conn)]
    if cb is not None:
        lavori += [("", cb["versione"], None, list(x), True) for x in _in_panchina(conn)]
    fatti = []
    for prop, versione, bk, (voce, mid, giro), fuori in lavori:
        if conn.execute("SELECT 1 FROM stato_dal_vivo WHERE destinazione = 'prop' AND giro_id = %s AND "
                        "perimetro_versione = %s AND prop = %s AND book_versione = %s",
                        (giro["id"], per["versione"], prop, versione)).fetchone():
            continue
        try:
            d = calcola(conn, voce, mid, giro, per, prop, versione, bk)
        except SenzaBase as e:
            if fuori:                       # fuori dal book senza OOS non c'è confronto: niente riga, un trattino
                continue
            d = {"slug": voce["slug"], "errore": str(e), "trade": 0, "stato": None, "prop": prop}
        except Exception as e:              # noqa: BLE001 - un modello di panchina non ferma il book né gli altri
            if not fuori:
                raise
            log.warning("in avanti contro il backtest, %s: %s", voce["slug"], e)
            continue
        conn.execute("INSERT INTO stato_dal_vivo (destinazione, modello_id, giro_id, perimetro_versione, prop, "
                     "book_versione, stato, trade, dettagli) VALUES ('prop',%s,%s,%s,%s,%s,%s,%s,%s) "
                     "ON CONFLICT DO NOTHING",
                     (mid, giro["id"], per["versione"], prop, versione, d.get("stato"), d.get("trade", 0),
                      json.dumps(d)))
        fatti.append({"slug": voce["slug"], "prop": prop, "stato": d.get("stato"), "errore": d.get("errore"),
                      **({"tipo": "panchina"} if fuori else {})})
    return fatti


def elenco(conn: psycopg.Connection, destinazione: str = "prop") -> dict:
    """L'ultimo stato di ogni strategia nel book di ogni prop (una riga per strategia e prop), con i dettagli, e quello
    di prima (se è cambiato)."""
    per = impostazioni.ultima(conn, "perimetro")
    out = []
    for prop, voce, mid, giro in _attuali(conn):
        righe = conn.execute("SELECT id, stato, perimetro_versione, book_versione, giro_id, dettagli, creato_il "
                             "FROM stato_dal_vivo WHERE destinazione = %s AND modello_id = %s AND prop = %s "
                             "ORDER BY id DESC LIMIT 2", (destinazione, mid, prop)).fetchall()
        if not righe:
            out.append({"slug": voce["slug"], "prop": prop, "dal": voce["dal"], "stato": None, "dettagli": None})
            continue
        r = righe[0]
        out.append({"slug": voce["slug"], "prop": prop, "dal": voce["dal"], "id": r[0], "stato": r[1],
                    "perimetro_versione": r[2], "book_versione": r[3], "giro_id": r[4], "dettagli": r[5],
                    "il": r[6].isoformat(), "prima": righe[1][1] if len(righe) > 1 else None})
    soglie = (per["corpo"]["destinazioni"].get(destinazione) or {}).get("stati") if per else None
    return {"destinazione": destinazione, "perimetro_versione": per and per["versione"],
            "libri": {k: v["versione"] for k, v in impostazioni.libri(conn).items()},
            "soglie": soglie, "strategie": out}


def _riga(r: tuple) -> dict:
    return {"id": r[0], "stato": r[1], "giro_id": r[2], "perimetro_versione": r[3], "book_versione": r[4],
            "dettagli": r[5], "il": r[6].isoformat(), "prop": r[7]}


def per_modelli(conn: psycopg.Connection, mids: list[int], con_dettagli: bool = False) -> dict[int, dict]:
    """Il confronto più recente di ogni modello (book o panchina) che ne ha uno: {modello_id: {stato, prima, il, ...}}.
    Senza i dettagli solo i numeri per la tabella del Paperlab (stato, ultimi N trade, drawdown, ventaglio, sana);
    chi non ha un OOS non c'è."""
    out: dict[int, dict] = {}
    for mid in mids:
        righe = conn.execute("SELECT id, stato, giro_id, perimetro_versione, book_versione, dettagli, creato_il, prop "
                             "FROM stato_dal_vivo WHERE destinazione = 'prop' AND modello_id = %s "
                             "ORDER BY id DESC LIMIT 40", (mid,)).fetchall()
        if not righe:
            continue
        r = _riga(righe[0])
        x = r.pop("dettagli")
        if x.get("errore"):
            continue
        r["prima"] = next((x[1] for x in righe[1:] if x[7] == righe[0][7]), None)     # lo stato di prima, della stessa prop
        if con_dettagli:
            r["dettagli"] = x
        else:
            w = (x.get("finestra") or {}).get("n", 20)
            r.update(trade=x["trade"], senza_soglie=x["soglie"] is None,
                     finestra=next((f for f in x["finestre"] if f["n"] == w), None),
                     drawdown=x["drawdown"], sana=x.get("sana"),
                     ventaglio=(x.get("ventaglio") or {}).get("percentile"),
                     oos=x["oos"]["nome_file"], netto=x["riepilogo"]["vivo"]["netto"])
        out[mid] = r
    return out
