"""Il calcolo di via A e gate marginale di una versione contro il book di una prop, senza scrivere niente.

Era il cuore della prova d'ingresso della prop (tolta il 17/12/2026: ogni prop ha il suo book e si cambia senza prove).
Resta qui, non esposto da nessuna API né dal desk, perché la fase 2 (via A e gate marginale nella pagina della
strategia) ne ha bisogno e i suoi numeri sono coperti da test d'oro (il gate marginale di lab.py). Nessuna riga in
`ingresso`, nessuna voce nelle catene, nessuno stato: chi lo chiama decide che farne.
"""
from __future__ import annotations

import json

import psycopg

from lab import giudice, impostazioni, ingressi, simulatore, slippage, strategie
from lab.strategie import Rifiutata


def calcola(conn: psycopg.Connection, slug: str, prop: str, micro: float = 1.0, dal: str | None = None,
            al: str | None = None, informativo: bool = False) -> dict:
    """{esito, via, metriche, avvisi, output, opzioni, verifica_versione, prop_eval_versione}: la versione `slug`
    contro il book in vigore di `prop` (le soglie di verifica_prop, i costi della prop del book).
    informativo (la pagina della strategia): le soglie del perimetro sull'OOS non bloccano, e se la strategia è già
    nel book la misura è inversa: il book senza di lei contro il book con lei (opzioni.inversa)."""
    if micro <= 0:
        raise Rifiutata("micro della versione: maggiore di zero")
    bk = impostazioni.ultima(conn, "book", prop)
    if bk is None:
        raise Rifiutata(f"nessun book per {prop}: salvalo prima in Simulatore → Prop")
    corpo = bk["corpo"]
    oos, is_ = ingressi._oos_e_is(conn, slug)
    if oos is None or is_ is None:
        raise Rifiutata(f"{slug}: servono l'IS e l'OOS giudicati validi (la costruzione finisce all'OOS)")
    pe = impostazioni.ultima(conn, "prop_eval")
    vp = impostazioni.ultima(conn, "verifica_prop")
    if pe is None or vp is None:
        raise Rifiutata("nessuna verifica_prop o prop_eval: lancia prima lab.semina")
    programma = pe["corpo"]["programmi"].get(prop)
    if programma is None:
        raise Rifiutata(f"la prop del book {prop!r} non è in prop_eval")
    per_v, tick_di = simulatore.tick_perimetro(conn)
    soglia_oos = ingressi._soglia_oos(conn, per_v, oos, is_, tick_di, "prop") if not informativo else None
    if soglia_oos and soglia_oos["mancano"]:
        raise Rifiutata(f"{slug}: l'OOS non supera le soglie del perimetro v{per_v} per la prop: "
                        + "; ".join(soglia_oos["mancano"]))
    modello = impostazioni.modello(conn, "verifica_prop", vp["versione"])
    modello = modello.model_copy(update={"gate_marginale": modello.gate_marginale.model_copy(update={"prop": prop})})
    avvisi: list[str] = []
    slip_micro: dict[int, tuple[float, float]] = {}       # report -> (slippage del micro, tick per lato)

    def parte(rid: int, m: float) -> tuple:
        rep = strategie.report(conn, rid, con_trade=False)
        tick = tick_di(slippage.simbolo(rep["settings"]))
        c_rep, c_mic, avv, slip = simulatore._costi(rep["settings"], programma, tick)
        if avv and avv not in avvisi:
            avvisi.append(avv)
        slip_micro[rid] = slip, tick
        return rep["nome_file"], strategie.xlsx(conn, rid)[1], float(m), c_rep, c_mic

    libro, usati = [], []
    inversa = informativo and any(v["slug"] == slug for v in corpo["strategie"])
    if inversa:
        micro = next(v["micro"] for v in corpo["strategie"] if v["slug"] == slug)
        if len(corpo["strategie"]) < 2:
            raise Rifiutata(f"{slug} è l'unica del book di {prop}: non c'è un book senza di lei da confrontare")
    for v in corpo["strategie"]:                    # nel book: l'OOS giudicato, o l'ultimo caricato
        if inversa and v["slug"] == slug:
            continue
        o = ingressi._oos_e_is(conn, v["slug"])[0] or strategie.rappresentativi(
            conn, v["slug"], strategie.eventi(conn, v["slug"])).get("oos")
        if o is None:
            raise Rifiutata(f"il book ha {v['slug']}, che non ha un OOS")
        libro.append(parte(o, v["micro"]))
        usati.append({"slug": v["slug"], "report_id": o, "micro": v["micro"]})
    cand = parte(oos, micro)
    if strategie.report(conn, oos, con_trade=False)["fonte"] == "motore":
        avvisi.append("OOS dal motore Python: il report definitivo è la replica in MultiCharts")
    is_rep = strategie.report(conn, is_, con_trade=False)
    try:
        r = giudice.giudica_prop((is_rep["nome_file"], strategie.xlsx(conn, is_)[1]), cand, libro, modello,
                                 pe["corpo"], dal, al)
    except giudice.ErroreGiudizio as e:
        raise Rifiutata(str(e)) from None
    if r["script_dice"] is not None and r["script_dice"] != r["metriche"]["book_esito"]:
        avvisi.append(f"con le sue costanti gate_marginale direbbe {r['script_dice']}: le soglie di verifica_prop "
                      f"v{vp['versione']} sono diverse da quelle del codice")
    opzioni = {"micro": micro, "dal": dal, "al": al, "prop": prop, "inversa": inversa, "oos_report_id": oos, "is_report_id": is_,
               "book": usati, "book_versione": bk["versione"],
               "costi": {"report_rt": cand[3], "micro_rt": cand[4], "slippage_micro_rt": slip_micro[oos][0],
                         "slippage_tick_per_lato": slip_micro[oos][1], "perimetro_versione": per_v},
               "soglia_oos": soglia_oos}
    return {"esito": r["esito_script"], "via": r["via"], "metriche": r["metriche"], "avvisi": avvisi,
            "output": r["output"], "opzioni": opzioni, "verifica_versione": vp["versione"],
            "prop_eval_versione": pe["versione"]}


# ---------------------------------------------------------------- la pagina della strategia (fase 2, informativa)

def _criteri_via_a(m: dict, g, fase: str, dd_is: float | None = None) -> list[dict]:
    return [{"id": c["id"], "nome": c["nome"], "ok": bool(c["ok"]), "valore": c["valore"], "mostra": c["mostra"]}
            for c in giudice.criteri_gate(m, g, fase, dd_is)]


def via_a(conn: psycopg.Connection, slug: str) -> dict:
    """La via A come checklist: IS e OOS giudicati validi misurati contro le soglie di verifica_prop (via_a, gate_oos)
    e il trade peggiore dell'IS contro trade_peggiore_per_micro_max. Niente scritto, niente deciso."""
    import os
    import tempfile
    from pathlib import Path
    vp = impostazioni.ultima(conn, "verifica_prop")
    if vp is None:
        raise Rifiutata("nessuna verifica_prop: lancia prima lab.semina")
    m = impostazioni.modello(conn, "verifica_prop", vp["versione"])
    oos, is_ = ingressi._oos_e_is(conn, slug)
    out = {"verifica_versione": vp["versione"], "disponibile": oos is not None and is_ is not None,
           "mancano": [f for f, r in (("IS", is_), ("OOS", oos)) if r is None],
           "is": None, "oos": None, "trade_peggiore": None, "via_a": None, "report": {"is": is_, "oos": oos}}
    if not out["disponibile"]:
        return out
    met = {}
    with tempfile.TemporaryDirectory(prefix="via_a_") as tmp:
        for fase, rid in (("is", is_), ("oos", oos)):
            nome, dati = strategie.xlsx(conn, rid)
            path = os.path.join(tmp, f"{fase}_{os.path.basename(nome)}")
            Path(path).write_bytes(dati)
            try:
                met[fase] = giudice.misura_report(path)[1]
            except giudice.ErroreGiudizio as e:
                raise Rifiutata(str(e)) from None
    out["is"] = {"criteri": _criteri_via_a(met["is"], m.via_a, "is"), "n": met["is"]["n"]}
    out["oos"] = {"criteri": _criteri_via_a(met["oos"], m.gate_oos, "oos", met["is"]["dd"]), "n": met["oos"]["n"]}
    pegg = -met["is"]["peggiore"] / 10.0
    out["trade_peggiore"] = {"valore": round(pegg, 2), "max": m.trade_peggiore_per_micro_max,
                             "ok": pegg <= m.trade_peggiore_per_micro_max}
    out["via_a"] = all(c["ok"] for f in ("is", "oos") for c in out[f]["criteri"])
    return out


_RIGA = r"^{}\s+([\d.]+)%\s+([\d.]+)%"


def _probabilita(testo: str) -> dict | None:
    """Le probabilità di passare del gate marginale (iid e contiguo): senza e con la candidata."""
    import re
    r = {}
    for k, nome in (("senza", "book"), ("con", r"book \+ candidata")):
        mt = re.search(_RIGA.format(nome), testo, re.M)
        if not mt:
            return None
        r[k] = {"iid": float(mt.group(1)), "contiguo": float(mt.group(2))}
    return r


def misure(conn: psycopg.Connection, slug: str, prop: str | None = None) -> list[dict]:
    """Quante volte la strategia è stata misurata contro il book (versione) di ogni prop che ne ha uno, con l'ultima."""
    from lab import book as _book
    out = []
    for k, bk in sorted(impostazioni.libri(conn).items()):
        if prop is not None and k != prop:
            continue
        v = bk["versione"]
        n = conn.execute("SELECT count(*) FROM misura_book WHERE slug = %s AND prop = %s AND book_versione = %s",
                         (slug, k, v)).fetchone()[0]
        tot = conn.execute("SELECT count(*) FROM misura_book WHERE slug = %s AND prop = %s", (slug, k)).fetchone()[0]
        ult = conn.execute("SELECT id, risultato, creata_il FROM misura_book WHERE slug = %s AND prop = %s "
                           "AND book_versione = %s ORDER BY id DESC LIMIT 1", (slug, k, v)).fetchone()
        nome = _book.prop_eval(conn).get(k, {}).get("nome", k)
        out.append({"prop": k, "nome": nome, "book_versione": v, "nel_book": any(x["slug"] == slug for x in bk["corpo"]["strategie"]),
                    "volte": n, "volte_tutte_le_versioni": tot,
                    "ultima": None if ult is None else {**ult[1], "id": ult[0], "creata_il": ult[2].isoformat()}})
    return out


def misura(conn: psycopg.Connection, slug: str, prop: str, autore: str, micro: float | None = None,
           dal: str | None = None, al: str | None = None) -> dict:
    """Misura la strategia contro il book in vigore di `prop` (gate marginale con i parametri di verifica_prop;
    se è già nel book, la misura inversa) e scrive una riga in misura_book: il contatore. Solo informativa."""
    strategie.strategia(conn, slug)
    bk = impostazioni.ultima(conn, "book", prop)
    if bk is None:
        raise Rifiutata(f"nessun book per {prop}: la misura è contro il book di una prop che ne ha uno")
    nel = next((v["micro"] for v in bk["corpo"]["strategie"] if v["slug"] == slug), None)
    r = calcola(conn, slug, prop, micro=micro if micro is not None else (nel or 1.0), dal=dal, al=al, informativo=True)
    pe = impostazioni.ultima(conn, "prop_eval")["corpo"]["programmi"][prop]
    vp = impostazioni.modello(conn, "verifica_prop", r["verifica_versione"])
    gm = r["metriche"].get("book") or {}
    tp = r["metriche"]["trade_peggiore_per_micro"]
    criteri = [{"nome": c["nome"], "ok": c["ok"]} for c in (r["metriche"].get("book_criteri") or [])]
    criteri.append({"nome": f"trade peggiore dell'IS <= ${vp.trade_peggiore_per_micro_max:g} per micro", "ok": r["metriche"]["trade_peggiore_ok"],
                    "valore": tp})
    res = {"slug": slug, "prop": prop, "book_versione": bk["versione"], "inversa": r["opzioni"]["inversa"],
           "micro": r["opzioni"]["micro"], "esito": r["metriche"]["book_esito"],
           "probabilita": _probabilita(r["output"]),
           "delta_iid_pp": gm.get("delta_iid_pp"), "delta_contiguo_pp": gm.get("delta_contiguo_pp"),
           "giornata_peggiore": gm.get("giornata_peggiore"), "dll": pe.get("dll"),
           "avg_candidata_per_micro": gm.get("avg_candidata_per_micro"), "criteri": criteri,
           "trade_peggiore": {"valore": tp, "max": vp.trade_peggiore_per_micro_max,
                              "ok": r["metriche"]["trade_peggiore_ok"]},
           "n_sim": vp.gate_marginale.n_sim, "seed": vp.gate_marginale.seed,
           "verifica_versione": r["verifica_versione"], "prop_eval_versione": r["prop_eval_versione"],
           "avvisi": r["avvisi"], "output": r["output"], "book": r["opzioni"]["book"]}
    with conn.transaction():
        mid = conn.execute(
            "INSERT INTO misura_book (slug, prop, book_versione, inversa, micro, esito, risultato, autore) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id, creata_il",
            (slug, prop, bk["versione"], res["inversa"], res["micro"], res["esito"] or "non passa",
             json.dumps(res), autore)).fetchone()
    res["id"], res["creata_il"] = mid[0], mid[1].isoformat()
    res["volte"] = conn.execute("SELECT count(*) FROM misura_book WHERE slug = %s AND prop = %s AND book_versione = %s",
                                (slug, prop, bk["versione"])).fetchone()[0]
    return res
