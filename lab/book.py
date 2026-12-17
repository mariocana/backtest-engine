"""I book delle prop (17/12/2026): ogni prop di prop_eval può avere il suo book, una catena di versioni per prop
(impostazione `book`, chiave = la prop). Qui la vista per il desk: le prop con il loro book e, per un book, ogni voce
con il t dell'IS e dell'OOS, confrontati con le soglie del perimetro in vigore per la destinazione prop
(`t_min` per l'IS, `oos_t_min` per l'OOS), lette dal Lab e non scritte nel codice.

Niente prove d'ingresso, stati delle versioni o deroghe: il book si cambia salvando una versione nuova
(POST /api/impostazioni/book). Il t è quello di misura.misura sui trade del report, per 1 contratto, con lo slippage
del perimetro (come le soglie del perimetro, lab/ingressi._soglia_oos): solo un numero da guardare, non decide niente.
"""
from __future__ import annotations

import math

import psycopg

from lab import impostazioni, ingressi, simulatore
from lab.strategie import NonTrovata


def prop_eval(conn: psycopg.Connection) -> dict:
    pe = impostazioni.ultima(conn, "prop_eval")
    if pe is None:
        raise NonTrovata("nessuna prop_eval: lancia prima lab.semina")
    return pe["corpo"]["programmi"]


def elenco(conn: psycopg.Connection) -> dict:
    """Le prop di prop_eval (l'elenco viene da lì), ognuna con il suo book in vigore o nessuno."""
    libri = impostazioni.libri(conn)
    out = []
    for k, p in prop_eval(conn).items():
        b = libri.get(k)
        out.append({"prop": k, "nome": p["nome"], "conto": p["conto"],
                    "book": None if b is None else {
                        "versione": b["versione"], "strategie": len(b["corpo"]["strategie"]),
                        "micro": sum(v["micro"] for v in b["corpo"]["strategie"])}})
    return {"prop": out}


def _t(conn: psycopg.Connection, rid: int | None, tick_di) -> tuple[float | None, int | None, str | None]:
    """(t, trade, perché non c'è) di un report."""
    if rid is None:
        return None, None, "manca"
    try:
        m = ingressi._misura_report(conn, rid, tick_di)
    except ValueError as e:                       # meno di due trade, o nessuno perso
        return None, None, str(e)
    t = m.get("t")
    return (None if t is None or not math.isfinite(t) else round(float(t), 3)), m.get("trade"), None


def vista(conn: psycopg.Connection, prop: str) -> dict:
    """Il book in vigore di una prop, con il t IS e OOS di ogni voce e le soglie del perimetro."""
    programmi = prop_eval(conn)
    if prop not in programmi:
        raise NonTrovata(f"{prop!r} non è una prop di prop_eval ({', '.join(programmi)})")
    b = impostazioni.ultima(conn, "book", prop)
    per = impostazioni.ultima(conn, "perimetro")
    d = ((per or {}).get("corpo", {}).get("destinazioni") or {}).get("prop") or {}
    soglie = {"t_min": d.get("t_min"), "oos_t_min": d.get("oos_t_min")}
    out = {"prop": prop, "nome": programmi[prop]["nome"], "versione": b["versione"] if b else None,
           "corpo": b["corpo"] if b else None, "perimetro_versione": per["versione"] if per else None,
           "soglie": soglie, "strategie": []}
    if b is None:
        return out
    _, tick_di = simulatore.tick_perimetro(conn)
    for v in b["corpo"]["strategie"]:
        r = conn.execute("SELECT titolo FROM strategia WHERE slug = %s", (v["slug"],)).fetchone()
        oos, is_ = ingressi._oos_e_is(conn, v["slug"])
        t_is, n_is, perche_is = _t(conn, is_, tick_di)
        t_oos, n_oos, perche_oos = _t(conn, oos, tick_di)
        sotto = lambda t, s: None if t is None or s is None else t < s
        out["strategie"].append({
            "slug": v["slug"], "titolo": r[0] if r else v["slug"], "micro": v["micro"],
            "t_is": t_is, "trade_is": n_is, "sotto_is": sotto(t_is, soglie["t_min"]), "nota_is": perche_is,
            "t_oos": t_oos, "trade_oos": n_oos, "sotto_oos": sotto(t_oos, soglie["oos_t_min"]), "nota_oos": perche_oos})
    return out
