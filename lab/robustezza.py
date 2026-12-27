"""La robustezza di una versione (09/12/2026, fase 6 del piano del live): i controlli che non chiedono di rifare
le run, sui trade dell'IS che il Lab ha già.

Gli 11 controlli della fase 6 (decisi da Mario il 09/12/2026):
- senza griglia, qui: 1 costi ×2, 2 costi ×4, 3 profit factor senza i 5 trade migliori, 4 permutazione del segno,
  5 anni dell'IS, 6 DSR;
- con la griglia (run `griglia`, solo per le idee con gli intervalli nella SPEC): 7 parametri vicini, 8 quota della
  griglia in guadagno, 9 walk-forward anno per anno dentro l'IS, 10 segmenti del walk-forward in fila, 11 PBO.

Solo l'IS: l'OOS resta guardato una volta sola (decisione c). Il gate è informativo: senza le soglie nel perimetro
(`robustezza`, scritte da Mario) il Lab dà i numeri e nessun esito. Il conto delle prove del DSR è il numero di
versioni della famiglia (più i punti della griglia, quando c'è): scritto così perché non scivoli.

Tutto per 1 contratto intero, con lo slippage del perimetro che il report non ha (come la prova d'ingresso).
"""
from __future__ import annotations

import math
import random
import statistics as st
import re
from collections import defaultdict

import psycopg

from lab import impostazioni, ingressi, simulatore, slippage, strategie

PERMUTAZIONI, SEME = 5000, 20261209
COSTI_K = (1, 2, 4)
MIGLIORI_TOLTI = 5


class SenzaIS(Exception):
    pass


# ---------------------------------------------------------------- i conti, puri

def _t(d: list[float]) -> float | None:
    if len(d) < 2:
        return None
    dev = st.stdev(d)
    return st.mean(d) / dev * math.sqrt(len(d)) if dev > 0 else None


def pf(d: list[float]) -> float | None:
    vinti, persi = sum(x for x in d if x > 0), -sum(x for x in d if x < 0)
    return vinti / persi if persi > 0 else None


def costi(d: list[float], costo: float | list[float], ks=COSTI_K, pesi: list[float] | None = None) -> list[dict]:
    """Con i costi moltiplicati per k: ogni trade paga (k − 1) volte in più commissioni e slippage. pesi: la
    quantità di ogni trade se la taglia è variabile (il costo del trade è costo x quantità)."""
    out = []
    for k in ks:
        if isinstance(costo, list):                  # commissione in percentuale: ogni trade ha il suo costo
            x = [v - (k - 1) * c * w for v, c, w in zip(d, costo, pesi or [1.0] * len(d))]
        else:
            x = [v - (k - 1) * costo for v in d] if pesi is None else [v - (k - 1) * costo * w for v, w in zip(d, pesi)]
        out.append({"k": k, "netto": sum(x), "media": st.mean(x), "t": _t(x), "pf": pf(x)})
    return out


def senza_migliori(d: list[float], n: int = MIGLIORI_TOLTI) -> dict:
    resto = sorted(d)[:-n] if len(d) > n else []
    return {"tolti": n, "pf": pf(resto), "netto": sum(resto), "t": _t(resto)}


def permutazione_segno(d: list[float], n: int = PERMUTAZIONI, seme: int = SEME) -> dict:
    """Quante volte, cambiando a caso il segno dei trade, la media è almeno quella vera: se la strategia non sa da
    che parte stare, il segno di ogni trade è un lancio di moneta. p = (1 + volte) / (1 + n)."""
    rnd = random.Random(seme)
    vera, m = sum(d), len(d)
    volte = 0
    for _ in range(n):
        bit = rnd.getrandbits(m)
        s = 0.0
        for i, v in enumerate(d):
            s += v if (bit >> i) & 1 else -v
        volte += s >= vera
    return {"p": (1 + volte) / (1 + n), "permutazioni": n}


def anni(datati: list[tuple[str, float]]) -> list[dict]:
    """Per anno di uscita: trade, netto, t."""
    per = defaultdict(list)
    for quando, v in datati:
        per[quando[:4]].append(v)
    return [{"anno": a, "trade": len(x), "netto": sum(x), "t": _t(x)} for a, x in sorted(per.items())]


def _phi(x: float) -> float:
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def _phi_inv(p: float) -> float:
    """L'inversa della normale (Acklam), basta per il DSR."""
    a = (-3.969683028665376e+01, 2.209460984245205e+02, -2.759285104469687e+02, 1.383577518672690e+02,
         -3.066479806614716e+01, 2.506628277459239e+00)
    b = (-5.447609879822406e+01, 1.615858368580409e+02, -1.556989798598866e+02, 6.680131188771972e+01,
         -1.328068155288572e+01)
    c = (-7.784894002430293e-03, -3.223964580411365e-01, -2.400758277161838e+00, -2.549732539343734e+00,
         4.374664141464968e+00, 2.938163982698783e+00)
    e = (7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e+00, 3.754408661907416e+00)
    if p < 0.02425:
        q = math.sqrt(-2 * math.log(p))
        return (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / \
               ((((e[0] * q + e[1]) * q + e[2]) * q + e[3]) * q + 1)
    if p > 1 - 0.02425:
        return -_phi_inv(1 - p)
    q = p - 0.5
    r = q * q
    return (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q / \
           (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1)


def dsr(d: list[float], prove: int) -> dict:
    """Deflated Sharpe Ratio (Bailey e López de Prado, 2014), sul Sharpe per trade: la probabilità che il Sharpe vero
    sia sopra il migliore che ci si aspetta dal caso dopo `prove` tentativi. Con una prova sola è il PSR."""
    n = len(d)
    m, dev = st.mean(d), st.pstdev(d)
    if n < 3 or dev == 0:
        return {"dsr": None, "sharpe": None, "sharpe_caso": None, "prove": prove}
    sr = m / dev
    g3 = sum((x - m) ** 3 for x in d) / n / dev ** 3
    g4 = sum((x - m) ** 4 for x in d) / n / dev ** 4
    gamma = 0.5772156649015329
    sr0 = 0.0
    if prove > 1:
        sr0 = math.sqrt(1 / (n - 1)) * ((1 - gamma) * _phi_inv(1 - 1 / prove) +
                                        gamma * _phi_inv(1 - 1 / (prove * math.e)))
    den = 1 - g3 * sr + (g4 - 1) / 4 * sr * sr
    z = (sr - sr0) * math.sqrt(n - 1) / math.sqrt(den) if den > 0 else float("nan")
    return {"dsr": _phi(z), "sharpe": sr, "sharpe_caso": sr0, "prove": prove, "asimmetria": g3, "curtosi": g4}


def controlli(datati: list[tuple[str, float]], costo: float | list[float], prove: int, soglie: dict | None = None,
              pesi: list[float] | None = None) -> dict:
    """I 6 controlli senza griglia. `soglie` (perimetro.robustezza) decide gli esiti; senza, solo i numeri."""
    d = [v for _, v in datati]
    c = costi(d, costo, pesi=pesi)
    out = {
        "costi_x2": c[1], "costi_x4": c[2], "costi_x1": c[0],
        "costo_per_trade": st.mean(costo) if isinstance(costo, list) else costo,
        "senza_migliori": senza_migliori(d),
        "permutazione": permutazione_segno(d),
        "anni": anni(datati),
        "dsr": dsr(d, prove),
    }
    out["esiti"] = esiti(out, soglie) if soglie else None
    return out


def esiti(out: dict, s: dict) -> dict:
    """{controllo: True/False/None} con le soglie del perimetro."""
    anni_ = out["anni"]
    pos = sum(a["netto"] > 0 for a in anni_)
    return {
        "costi_x2": out["costi_x2"]["netto"] > 0,
        "costi_x4": out["costi_x4"]["netto"] > 0,
        "senza_migliori": (out["senza_migliori"]["pf"] or 0) >= s["pf_senza_migliori_min"],
        "permutazione": out["permutazione"]["p"] <= s["permutazione_p_max"],
        "anni": bool(anni_) and pos / len(anni_) >= s["anni_in_guadagno_quota_min"],
        "dsr": out["dsr"]["dsr"] is not None and out["dsr"]["dsr"] >= s["dsr_min"],
    }


# ---------------------------------------------------------------- dal Lab

def _ha_python(conn: psycopg.Connection, slug: str) -> bool:
    return conn.execute("SELECT 1 FROM codice WHERE slug = %s AND linguaggio = 'python'", (slug,)).fetchone() is not None


def ultima_griglia(conn: psycopg.Connection, slug: str, codice_versione: int | None = None) -> dict | None:
    """L'ultima griglia fatta: quella del codice in vigore se c'è, altrimenti l'ultima di qualunque versione."""
    from lab import run
    q = ("SELECT r.id FROM run r JOIN run_esito e ON e.run_id = r.id WHERE r.slug = %s AND r.tipo = 'griglia' "
         "AND e.esito = 'fatta' {} ORDER BY r.id DESC LIMIT 1")
    r = None
    if codice_versione is not None:
        r = conn.execute(q.format("AND r.codice_versione = %s"), (slug, codice_versione)).fetchone()
    r = r or conn.execute(q.format(""), (slug,)).fetchone()
    return run.leggi(conn, r[0]) if r else None


def ultimo_ritardo(conn: psycopg.Connection, slug: str, codice_versione: int | None) -> dict | None:
    """L'ultimo ritardo di una barra fatto sul codice in vigore (mai quello di un'altra versione)."""
    from lab import run
    r = conn.execute("SELECT r.id FROM run r JOIN run_esito e ON e.run_id = r.id WHERE r.slug = %s "
                     "AND r.tipo = 'ritardo' AND e.esito = 'fatta' AND r.codice_versione = %s "
                     "ORDER BY r.id DESC LIMIT 1", (slug, codice_versione)).fetchone()
    if r is None:
        return None
    x = run.leggi(conn, r[0])
    return x["metriche"] | {"run_id": x["id"], "codice_versione": x["codice_versione"], "dal": x["dal"], "al": x["al"]}


def prove_della_famiglia(conn: psycopg.Connection, slug: str, report_id: int) -> int:
    """Le varianti IS della famiglia, contate come la verifica (verdetti.k_famiglia: insiemi distinti di input nei
    report IS della radice e dei discendenti, compreso questo). Ogni variante è un tentativo."""
    from lab import verdetti
    return verdetti.k_famiglia(conn, slug, report_id)


def calcola(conn: psycopg.Connection, slug: str) -> dict:
    _, is_id = ingressi._oos_e_is(conn, slug)
    if is_id is None:
        raise SenzaIS(f"{slug}: nessun IS di riferimento")
    rep = strategie.report(conn, is_id)
    per_v, tick_di = simulatore.tick_perimetro(conn)
    sett = rep["settings"]
    sim = slippage.simbolo(sett)
    ticks = tick_di(sim)
    slip_agg, avv = slippage.da_aggiungere(sett, ticks)
    tr = sorted((t for t in rep["trade"] if t["t_out"]), key=lambda t: t["t_out"])
    pesi = [slippage.peso(sett, t["qta"]) for t in tr] if slippage.taglia_variabile(sett) else None
    datati = [(t["t_out"], (t["profitto"] / (t["qta"] or 1) - slip_agg) * (1.0 if pesi is None else w))
              for t, w in zip(tr, pesi or [1.0] * len(tr))]
    if len(datati) < 3:
        raise SenzaIS(f"{slug}: l'IS ha {len(datati)} trade")
    rep_costi = slippage.del_report(sett)
    comm_rt = rep_costi["vera"]
    if rep_costi["pct"] is None:
        costo = slippage.costo_vero(sett, ticks)
    else:                                                # in percentuale: un costo per trade, dai suoi prezzi
        costo = [slippage.costo_vero(sett, ticks, t) for t in tr]
        comm_rt = st.mean(costo) - slippage.del_perimetro(sett, ticks)[0]
    per = impostazioni.ultima(conn, "perimetro")
    soglie = None
    if per is not None:
        r = impostazioni.modello(conn, "perimetro", per["versione"]).robustezza
        soglie = r.model_dump() if r is not None else None
    prove = prove_della_famiglia(conn, slug, is_id)
    k = strategie.codice(conn, slug, "python") if _ha_python(conn, slug) else None
    g = ultima_griglia(conn, slug, k["versione"] if k else None)
    if g is not None:
        prove *= len(g["metriche"]["punti"])          # ogni punto della griglia è un tentativo
    out = controlli(datati, costo, prove, soglie, pesi)
    out.update(slug=slug, report_id=is_id, nome_file=rep["nome_file"], fonte=rep["fonte"], trade=len(datati),
               dal=tr[0]["t_in"][:10], al=tr[-1]["t_out"][:10], perimetro_versione=per_v,
               slippage_tick_per_lato=ticks, commissione_rt=comm_rt, avviso=avv,
               griglia=None,
               ritardo=ultimo_ritardo(conn, slug, k["versione"]) if k else None)   # informativo, fuori dal conto
    if g is not None:                                 # i controlli 7-11, dall'ultima run griglia fatta
        kg = strategie.codice(conn, slug, "python", g["codice_versione"])
        out["griglia"] = esiti_griglia(g["metriche"], soglie) | {
            "run_id": g["id"], "codice_versione": g["codice_versione"], "spec_versione": kg["doc_versione"],
            "dal": g["dal"], "al": g["al"]}
    # la griglia è di una versione del codice (e della SPEC); l'IS dei controlli 1-6 può essere di un'altra
    out["is_spec_versione"] = rep.get("spec_versione")
    out["controlli"] = 11 if g is not None else 6       # sul book (storico) la griglia non c'è: 6
    out["passati"] = None
    if out["esiti"]:
        out["passati"] = sum(bool(v) for v in out["esiti"].values()) + (
            sum(bool(v) for v in out["griglia"]["esiti_griglia"].values()) if out["griglia"] else 0)
    return out


# ---------------------------------------------------------------- la griglia (controlli 7-11)
#
# Gli intervalli sono nella SPEC bloccata (decisione d), in un blocco
#     ```griglia
#     {"NomeInput": [v1, v2, v3], "AltroInput": [a, b]}
#     ```
# con i nomi degli input del Python (DEFAULT) e, in ogni lista, anche il valore della SPEC (quello del DEFAULT).
# La run `griglia` gira tutti i punti solo sull'IS (decisione c), in un solo processo, e la chiedono solo Mario e
# il giudice: in mano a chi scrive le idee una griglia è una macchina per trovare parametri fortunati.

MAX_PUNTI = 200                                  # ~10 s a punto su NQ a 1 minuto: il tempo della griglia è 4 run (run.TIMEOUT_GRIGLIA_S)
BLOCCHI_PBO = 10
_BLOCCO_RE = re.compile(r"```griglia[ \t]*\n(.*?)```", re.S)


class GrigliaNonValida(Exception):
    pass


def intervalli(testo_spec: str) -> dict[str, list[float]] | None:
    """Il blocco griglia della SPEC, o None se non c'è."""
    m = _BLOCCO_RE.findall(testo_spec or "")
    if not m:
        return None
    if len(m) > 1:
        raise GrigliaNonValida("la SPEC ha più di un blocco griglia")
    try:
        g = __import__("json").loads(m[0])
    except ValueError as e:
        raise GrigliaNonValida(f"il blocco griglia non è JSON: {e}") from None
    if not isinstance(g, dict) or not g:
        raise GrigliaNonValida("il blocco griglia è un oggetto input -> lista di valori")
    out = {}
    for k, v in g.items():
        if not isinstance(v, list) or len(v) < 2 or not all(isinstance(x, (int, float)) and not isinstance(x, bool)
                                                             for x in v):
            raise GrigliaNonValida(f"griglia {k}: almeno due numeri")
        if len(set(v)) != len(v):
            raise GrigliaNonValida(f"griglia {k}: valori ripetuti")
        out[k] = sorted(v)
    return out


def default_di(testo_python: str) -> dict:
    """Il DEFAULT del Python, letto senza eseguirlo (DEFAULT = dict(A=1, ...) o {...})."""
    import ast
    try:
        for n in ast.parse(testo_python).body:
            if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "DEFAULT" for t in n.targets):
                v = n.value
                if isinstance(v, ast.Call) and getattr(v.func, "id", None) == "dict" and not v.args \
                        and all(kw.arg for kw in v.keywords):
                    return {kw.arg: ast.literal_eval(kw.value) for kw in v.keywords}
                d = ast.literal_eval(v)
                if isinstance(d, dict):
                    return d
    except (ValueError, SyntaxError) as e:
        raise GrigliaNonValida(f"il DEFAULT del Python non si legge senza eseguirlo ({e}): scrivilo con valori fissi") from None
    raise GrigliaNonValida("il Python non ha un DEFAULT con valori fissi")


def punti(interv: dict[str, list[float]], default: dict) -> list[dict]:
    """Tutti i punti della griglia: ogni combinazione dei valori, gli altri input al DEFAULT."""
    import itertools
    ignoti = sorted(set(interv) - set(default))
    if ignoti:
        raise GrigliaNonValida(f"input che il Python non ha: {ignoti}; i suoi sono {sorted(default)}")
    for k, v in interv.items():
        if default[k] not in v:
            raise GrigliaNonValida(f"griglia {k}: manca il valore della SPEC ({default[k]})")
    nomi = sorted(interv)
    out = [dict(zip(nomi, c)) for c in itertools.product(*(interv[k] for k in nomi))]
    if len(out) > MAX_PUNTI:
        raise GrigliaNonValida(f"la griglia ha {len(out)} punti, il massimo è {MAX_PUNTI}")
    return out


def _t_da(n: float, s: float, s2: float) -> float | None:
    if n < 2:
        return None
    var = (s2 - s * s / n) / (n - 1)
    return (s / n) / math.sqrt(var) * math.sqrt(n) if var > 0 else None


def vicini(pts: list[dict], interv: dict, centro: dict) -> list[dict]:
    """I punti a un passo (o meno) dal centro in ogni input, centro escluso."""
    idx = {k: {x: i for i, x in enumerate(v)} for k, v in interv.items()}
    c = {k: idx[k][centro[k]] for k in interv}
    return [p for p in pts if p["p"] != {k: centro[k] for k in interv}
            and all(abs(idx[k][p["p"][k]] - c[k]) <= 1 for k in interv)]


def walk_forward(pts: list[dict]) -> dict | None:
    """Anno per anno dentro l'IS: per ogni anno dal secondo, il punto con il netto più alto negli anni prima
    (finestra che cresce), e come va in quell'anno. In fila sono un pseudo-OOS dentro l'IS, non l'OOS vero."""
    anni_ = sorted({a for p in pts for a in p["anni"]})
    if len(anni_) < 2:
        return None
    segmenti = []
    n = s = s2 = 0.0
    for i, y in enumerate(anni_[1:], 1):
        prima = anni_[:i]
        best = max(pts, key=lambda p: (sum(p["anni"].get(a, [0, 0, 0])[1] for a in prima), -pts.index(p)))
        yn, ys, ys2 = best["anni"].get(y, [0, 0.0, 0.0])
        n, s, s2 = n + yn, s + ys, s2 + ys2
        segmenti.append({"anno": y, "scelti": best["p"], "netto": ys, "trade": yn})
    return {"anni": segmenti, "netto": s, "trade": n, "t": _t_da(n, s, s2),
            "quota_anni": sum(x["netto"] > 0 for x in segmenti) / len(segmenti)}


def pbo(pts: list[dict], blocchi: int = BLOCCHI_PBO) -> float | None:
    """Probability of Backtest Overfitting (Bailey, Borwein, López de Prado, Zhu), con la CSCV sui mesi: i mesi
    in `blocchi` pezzi contigui; per ogni metà scelta come IS, il migliore dell'IS dove si piazza nell'altra metà.
    PBO = quante volte finisce sotto la mediana."""
    import itertools
    mesi = sorted({m for p in pts for m in p["mesi"]})
    if len(pts) < 2 or len(mesi) < 2 * blocchi:
        return None
    taglio = [mesi[round(i * len(mesi) / blocchi):round((i + 1) * len(mesi) / blocchi)] for i in range(blocchi)]
    per = [[sum(p["mesi"].get(m, 0.0) for m in b) for b in taglio] for p in pts]
    sotto = tot = 0
    for scelti in itertools.combinations(range(blocchi), blocchi // 2):
        fuori = [i for i in range(blocchi) if i not in scelti]
        is_ = [sum(x[i] for i in scelti) for x in per]
        oos = [sum(x[i] for i in fuori) for x in per]
        b = max(range(len(pts)), key=lambda j: (is_[j], -j))
        rango = sum(o < oos[b] for o in oos) + 0.5 * (sum(o == oos[b] for o in oos) - 1) + 1
        w = rango / (len(pts) + 1)
        sotto += math.log(w / (1 - w)) <= 0
        tot += 1
    return sotto / tot


def esiti_griglia(met: dict, soglie: dict | None) -> dict:
    pts, interv, centro = met["punti"], met["intervalli"], met["spec"]
    vic = vicini(pts, interv, centro)
    wf = walk_forward(pts)
    out = {"punti": len(pts), "intervalli": interv, "spec": centro,
           "vicini": {"n": len(vic), "quota": (sum(p["netto"] > 0 for p in vic) / len(vic)) if vic else None},
           "quota_in_guadagno": sum(p["netto"] > 0 for p in pts) / len(pts),
           "wf": wf, "pbo": pbo(pts),
           "heatmap": [{"p": p["p"], "netto": p["netto"], "t": p["t"], "trade": p["trade"]} for p in pts]}
    out["esiti_griglia"] = None
    if soglie:
        out["esiti_griglia"] = {
            "vicini": out["vicini"]["quota"] is not None and out["vicini"]["quota"] >= soglie["vicini_in_guadagno_quota_min"],
            "griglia": out["quota_in_guadagno"] >= soglie["griglia_in_guadagno_quota_min"],
            "wf": wf is not None and wf["quota_anni"] >= soglie["wf_anni_in_guadagno_quota_min"],
            "wf_fila": wf is not None and wf["netto"] > 0,
            "pbo": out["pbo"] is not None and out["pbo"] <= soglie["pbo_max"],
        }
    return out
