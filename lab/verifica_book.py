"""Il calcolo di via A e gate marginale di una versione contro il book di una prop, senza scrivere niente.

Era il cuore della prova d'ingresso della prop (tolta il 17/12/2026: ogni prop ha il suo book e si cambia senza prove).
Resta qui, non esposto da nessuna API né dal desk, perché la fase 2 (via A e gate marginale nella pagina della
strategia) ne ha bisogno e i suoi numeri sono coperti da test d'oro (il gate marginale di lab.py). Nessuna riga in
`ingresso`, nessuna voce nelle catene, nessuno stato: chi lo chiama decide che farne.
"""
from __future__ import annotations

import psycopg

from lab import giudice, impostazioni, ingressi, simulatore, slippage, strategie
from lab.strategie import Rifiutata


def calcola(conn: psycopg.Connection, slug: str, prop: str, micro: float = 1.0, dal: str | None = None,
            al: str | None = None) -> dict:
    """{esito, via, metriche, avvisi, output, opzioni, verifica_versione, prop_eval_versione}: la versione `slug`
    contro il book in vigore di `prop` (le soglie di verifica_prop, i costi della prop del book)."""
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
    soglia_oos = ingressi._soglia_oos(conn, per_v, oos, is_, tick_di, "prop")
    if soglia_oos["mancano"]:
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
    for v in corpo["strategie"]:                    # nel book: l'OOS giudicato, o l'ultimo caricato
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
    opzioni = {"micro": micro, "dal": dal, "al": al, "prop": prop, "oos_report_id": oos, "is_report_id": is_,
               "book": usati, "book_versione": bk["versione"],
               "costi": {"report_rt": cand[3], "micro_rt": cand[4], "slippage_micro_rt": slip_micro[oos][0],
                         "slippage_tick_per_lato": slip_micro[oos][1], "perimetro_versione": per_v},
               "soglia_oos": soglia_oos}
    return {"esito": r["esito_script"], "via": r["via"], "metriche": r["metriche"], "avvisi": avvisi,
            "output": r["output"], "opzioni": opzioni, "verifica_versione": vp["versione"],
            "prop_eval_versione": pe["versione"]}
