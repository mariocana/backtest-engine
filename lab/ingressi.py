"""Le destinazioni: dove gira una versione (02/12/2026, decisione di Mario).

Una strategia finisce all'OOS e non ha uno stato di giudizio. Ogni destinazione (prop: il book di una prop; live:
il portafoglio) dà a ogni versione viva, con un OOS, uno stato suo, calcolato e mai scritto a mano:

    esclusa      Mario l'ha esclusa per questa destinazione (con una nota; si riammette)
    attiva       è nel book in vigore (per il live: nel portafoglio, quando ci sarà)
    pronta       l'ultima prova d'ingresso, contro il book in vigore, passa
    non entra    l'ultima prova d'ingresso, contro il book in vigore, non passa
    da riprovare l'ultima prova è contro un book vecchio, o viene da lab.py
    da provare   nessuna prova

La prova d'ingresso (prop) è il calcolo della verifica prop: passa da sola con la via A, oppure se aggiunta al book
in vigore ne alza il pass rate fuori campione (gate marginale) con il trade peggiore dell'IS entro il limite per
micro. Le soglie sono quelle di verifica_prop; la prop è quella del book; i costi di ogni versione vengono dal suo
report e dalla prop (come nel simulatore), più lo slippage del perimetro. Prima del calcolo, la soglia sull'OOS del
perimetro (07/12/2026): l'OOS sotto i suoi minimi per la destinazione non entra. Una prova per versione e per versione del book: rifarla contro lo stesso
book finché passa non si può. Accanto, il contatore: quante simulazioni avevano già incluso la versione.

Le simulazioni restano libere e non decidono niente. Il book si cambia in Impostazioni: una versione nuova che entra
senza una prova passata contro il book di partenza vuole una `deroga` (blocco morbido, lab/impostazioni.py).
Il live ha lo stesso schema, ma finché verifica_live è una bozza la prova d'ingresso live non si fa.
"""
from __future__ import annotations

import json

import psycopg

from lab import catena, giudice, impostazioni, simulatore, slippage, strategie, verdetti
from lab.strategie import Doppione, NonTrovata, Rifiutata

DESTINAZIONI = ("prop", "live")
STATI = ("esclusa", "attiva", "pronta", "non entra", "da riprovare", "da provare")
_COLS = ("id, destinazione, slug, book_versione, storico, esito, via, micro, opzioni, metriche, avvisi, output, "
         "verifica_versione, prop_eval_versione, giudici, simulazioni_prima, nota, autore, creata_il")


def _dest(destinazione: str) -> None:
    if destinazione not in DESTINAZIONI:
        raise NonTrovata(f"destinazione {destinazione!r}: una di {DESTINAZIONI}")


def _riga(r: tuple, con_testo: bool = True) -> dict:
    d = dict(zip([c.strip() for c in _COLS.split(",")], r))
    d["creata_il"] = d["creata_il"].isoformat()
    d["micro"] = float(d["micro"]) if d["micro"] is not None else None
    if not con_testo:
        d.pop("output")
    return d


def prove(conn: psycopg.Connection, destinazione: str, slug: str | None = None, con_testo: bool = False) -> list[dict]:
    _dest(destinazione)
    sql = f"SELECT {_COLS} FROM ingresso WHERE destinazione = %s" + (" AND slug = %s" if slug else "") + " ORDER BY id"
    return [_riga(r, con_testo) for r in conn.execute(sql, (destinazione, slug) if slug else (destinazione,))]


def prova(conn: psycopg.Connection, ingresso_id: int) -> dict:
    r = conn.execute(f"SELECT {_COLS} FROM ingresso WHERE id = %s", (ingresso_id,)).fetchone()
    if r is None:
        raise NonTrovata(f"nessuna prova d'ingresso {ingresso_id}")
    return _riga(r)


def esclusione(conn: psycopg.Connection, destinazione: str, slug: str) -> dict | None:
    r = conn.execute("SELECT n, attiva, nota, autore, creata_il FROM esclusione WHERE destinazione = %s AND slug = %s "
                     "ORDER BY n DESC LIMIT 1", (destinazione, slug)).fetchone()
    return None if r is None else {"n": r[0], "attiva": r[1], "nota": r[2], "autore": r[3], "creata_il": r[4].isoformat()}


def simulazioni_con(conn: psycopg.Connection, slug: str, destinazione: str = "prop") -> int:
    """Quante simulazioni hanno incluso la versione (il contatore accanto alla prova d'ingresso): per la prop quelle
    delle prop, per il live quelle del conto personale (09/12/2026)."""
    modo = "coalesce(richiesta->>'modo', 'prop') = " + ("'prop'" if destinazione == "prop" else "'personale'")
    (n,) = conn.execute(f"SELECT count(*) FROM simulazione WHERE richiesta->'strategie' @> %s::jsonb AND {modo}",
                        (json.dumps([{"slug": slug}]),)).fetchone()
    return n


def _book(conn: psycopg.Connection) -> dict | None:
    return impostazioni.ultima(conn, "book")


def _oos_e_is(conn: psycopg.Connection, slug: str) -> tuple[int | None, int | None]:
    """L'OOS e l'IS della versione: quelli giudicati validi nel Lab; per lo storico quelli che lab.py aveva
    giudicato (i rappresentativi)."""
    ev = strategie.eventi(conn, slug)
    if strategie.importata(ev):
        rapp = strategie.rappresentativi(conn, slug, ev)
        return rapp.get("oos"), rapp.get("is")

    def giudicato(fase):
        f = verdetti.finale(conn, slug, fase)
        return verdetti.giudizio(conn, f["giudizio_id"])["report_id"] if f and f["esito"] == "valido" else None
    return giudicato("oos"), giudicato("is")


def _misura_report(conn: psycopg.Connection, rid: int, tick_di) -> dict:
    """misura.misura sui trade del report, per 1 contratto, con lo slippage del perimetro che il report non ha.
    tick_di: simbolo -> tick per lato (Perimetro.slippage)."""
    import misura
    rep = strategie.report(conn, rid)
    slip, _ = slippage.da_aggiungere(rep["settings"], tick_di(slippage.simbolo(rep["settings"])))
    tr = [t for t in rep["trade"] if t["t_out"]]
    dollari = [t["profitto"] / (t["qta"] or 1) - slip for t in tr]
    giorni = len({t["t_out"][:10] for t in tr}) or 1    # solo per i $ al giorno, che qui non contano
    return misura.misura(dollari, giorni)


def _soglia_oos(conn: psycopg.Connection, per_v: int | None, oos: int, is_: int, tick_di,
                destinazione: str) -> dict:
    """Le soglie del perimetro su IS e OOS (check_oos: errori standard o t, quota dell'IS, trade, code), con lo
    slippage."""
    out = {"perimetro_versione": per_v, "mancano": [], "oos": None, "is": None}
    if per_v is None:
        return out
    per = impostazioni.modello(conn, "perimetro", per_v)
    d = per.destinazioni.get(destinazione)
    if d is None or not d.soglie_ingresso():
        return out
    met = {}
    for fase, rid in (("oos", oos), ("is", is_)):
        try:
            met[fase] = _misura_report(conn, rid, tick_di)
        except ValueError as e:                           # meno di due trade, o nessuno perso
            out["mancano"].append(f"{fase.upper()} non misurabile: {e}")
            return out
        out[fase] = {k: (round(met[fase][k], 4) if isinstance(met[fase][k], float) else met[fase][k])
                     for k in ("trade", "wr", "null", "eccesso_pp", "errori_standard", "t", "media_per_trade",
                               "migliori_tolti", "t_senza_migliori", "quota_netto_migliori")}
    out["mancano"] = per.check_oos(met["oos"], met["is"], destinazione)
    return out


# ---------------------------------------------------------------- scrittura

def escludi(conn: psycopg.Connection, destinazione: str, slug: str, attiva: bool, nota: str, autore: str) -> dict:
    """Esclude una versione da una destinazione (o la riammette): una riga nuova, con la nota."""
    _dest(destinazione)
    if not (nota or "").strip():
        raise Rifiutata("serve una nota: perché la escludi (o la riammetti)")
    with conn.transaction():
        strategie._lock(conn, slug)
        s = strategie.strategia(conn, slug)
        prima = esclusione(conn, destinazione, slug)
        if bool(prima and prima["attiva"]) == attiva:
            raise Doppione(f"{slug} è già {'esclusa' if attiva else 'ammessa'} per {destinazione}")
        n = (prima or {}).get("n", 0) + 1
        conn.execute("INSERT INTO esclusione (destinazione, slug, n, attiva, nota, autore) VALUES (%s,%s,%s,%s,%s,%s)",
                     (destinazione, slug, n, attiva, nota.strip(), autore))
        catena.aggiungi(conn, s["catena"], "esclusione", {"idea": slug, "destinazione": destinazione, "attiva": attiva,
                                                         "nota": nota.strip(), "autore": autore})
    return esclusione(conn, destinazione, slug)


def prova_ingresso(conn: psycopg.Connection, destinazione: str, slug: str, autore: str, micro: float = 1.0,
                   dal: str | None = None, al: str | None = None) -> dict:
    """La prova d'ingresso di una versione contro il book in vigore. Si fa una volta per versione del book."""
    _dest(destinazione)
    if destinazione == "live":                         # il portafoglio live (fase 7): lab/live.py
        from lab import live
        return live.prova(conn, slug, autore, micro)
    if micro <= 0:
        raise Rifiutata("micro della versione: maggiore di zero")
    with conn.transaction():
        strategie._lock(conn, slug)
        s = strategie.strategia(conn, slug)
        st = strategie.stato(conn, slug)
        if st["uccisa"]:
            raise Rifiutata(f"{slug} è uccisa: non entra da nessuna parte")
        if st["ferma"]:
            raise Rifiutata(f"{slug} è ferma (replica in MultiCharts non ok: {', '.join(st['ferma'])}): prima si "
                            "capisce la differenza")
        if (e := esclusione(conn, destinazione, slug)) and e["attiva"]:
            raise Rifiutata(f"{slug} è esclusa dalla prop ({e['nota']}): riammettila prima")
        bk = _book(conn)
        if bk is None:
            raise Rifiutata("nessun book: salvalo prima in Impostazioni")
        corpo = bk["corpo"]
        if any(v["slug"] == slug for v in corpo["strategie"]):
            raise Rifiutata(f"{slug} è già nel book v{bk['versione']}")
        if conn.execute("SELECT 1 FROM ingresso WHERE destinazione = %s AND slug = %s AND book_versione = %s "
                        "AND NOT storico", (destinazione, slug, bk["versione"])).fetchone():
            raise Doppione(f"{slug} ha già una prova d'ingresso contro il book v{bk['versione']}: si riprova quando "
                           "il book cambia")
        oos, is_ = _oos_e_is(conn, slug)
        if oos is None or is_ is None:
            raise Rifiutata(f"{slug}: servono l'IS e l'OOS giudicati validi (la costruzione finisce all'OOS)")
        pe = impostazioni.ultima(conn, "prop_eval")
        vp = impostazioni.ultima(conn, "verifica_prop")
        if pe is None or vp is None:
            raise Rifiutata("nessuna verifica_prop o prop_eval: lancia prima lab.semina")
        prop = pe["corpo"]["programmi"].get(corpo["prop"])
        if prop is None:
            raise Rifiutata(f"la prop del book {corpo['prop']!r} non è in prop_eval")
        # la soglia sull'OOS e lo slippage, dal perimetro in vigore
        per_v, tick_di = simulatore.tick_perimetro(conn)
        soglia_oos = _soglia_oos(conn, per_v, oos, is_, tick_di, destinazione)
        if soglia_oos["mancano"]:
            raise Rifiutata(f"{slug}: l'OOS non supera le soglie del perimetro v{per_v} per la {destinazione}: "
                            + "; ".join(soglia_oos["mancano"]))
        # le soglie di verifica_prop, sulla prop del book
        modello = impostazioni.modello(conn, "verifica_prop", vp["versione"])
        modello = modello.model_copy(update={"gate_marginale": modello.gate_marginale.model_copy(
            update={"prop": corpo["prop"]})})
        avvisi: list[str] = []

        slip_micro: dict[int, tuple[float, float]] = {}       # report -> (slippage del micro, tick per lato)

        def parte(rid: int, m: float) -> tuple:
            rep = strategie.report(conn, rid, con_trade=False)
            tick = tick_di(slippage.simbolo(rep["settings"]))
            c_rep, c_mic, avv, slip = simulatore._costi(rep["settings"], prop, tick)
            if avv and avv not in avvisi:
                avvisi.append(avv)
            slip_micro[rid] = slip, tick
            return rep["nome_file"], strategie.xlsx(conn, rid)[1], float(m), c_rep, c_mic

        libro, usati = [], []
        for v in corpo["strategie"]:                    # nel book: l'OOS giudicato, o l'ultimo caricato
            o = _oos_e_is(conn, v["slug"])[0] or strategie.rappresentativi(conn, v["slug"],
                                                                          strategie.eventi(conn, v["slug"])).get("oos")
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
        sims = simulazioni_con(conn, slug, destinazione)
        opzioni = {"micro": micro, "dal": dal, "al": al, "prop": corpo["prop"], "oos_report_id": oos,
                   "is_report_id": is_, "book": usati,
                   "costi": {"report_rt": cand[3], "micro_rt": cand[4], "slippage_micro_rt": slip_micro[oos][0],
                             "slippage_tick_per_lato": slip_micro[oos][1], "perimetro_versione": per_v},
                   "soglia_oos": soglia_oos}
        (iid,) = conn.execute(
            "INSERT INTO ingresso (destinazione, slug, book_versione, esito, via, micro, opzioni, metriche, avvisi, "
            "output, verifica_versione, prop_eval_versione, giudici, simulazioni_prima, autore) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
            (destinazione, slug, bk["versione"], r["esito_script"], r["via"], micro, json.dumps(opzioni),
             json.dumps(r["metriche"]), json.dumps(avvisi), r["output"], vp["versione"], pe["versione"],
             json.dumps(giudice.sha_giudici()), sims, autore)).fetchone()
        catena.aggiungi(conn, s["catena"], "ingresso", {"idea": slug, "destinazione": destinazione, "ingresso_id": iid,
                                                       "book_versione": bk["versione"], "esito": r["esito_script"]})
    return prova(conn, iid)


# ---------------------------------------------------------------- lo stato per destinazione

def _stato(destinazione: str, slug: str, bk: dict | None, escl: dict | None, ultima: dict | None) -> str:
    """bk: il book (prop) o il portafoglio live; per il live senza portafoglio le prove sono contro la versione 0."""
    if escl and escl["attiva"]:
        return "esclusa"
    if bk and any(v["slug"] == slug for v in bk["corpo"]["strategie"]):
        return "attiva"
    if ultima is None:
        return "da provare"
    bv = bk["versione"] if bk else (0 if destinazione == "live" else None)
    if not ultima["storico"] and bv is not None and ultima["book_versione"] == bv:
        return "pronta" if ultima["esito"] == "passa" else "non entra"
    return "da riprovare"


def versioni(conn: psycopg.Connection, destinazione: str) -> dict:
    """Le versioni vive con un OOS, ognuna con il suo stato per la destinazione, l'ultima prova e il contatore."""
    _dest(destinazione)
    bk = _book(conn) if destinazione == "prop" else impostazioni.ultima(conn, "portafoglio_live")
    nel_book = {v["slug"]: v for v in (bk["corpo"]["strategie"] if bk else [])}
    tutte = prove(conn, destinazione)
    ultima = {}
    for p in tutte:                                     # per id: l'ultima vince
        ultima[p["slug"]] = p
    out = []
    for s in strategie.elenco(conn):
        if s["catena"] == "prova" or (s["uccisa"] and s["slug"] not in nel_book):
            continue                                    # un'uccisa nel book resta in vista, per toglierla
        oos, _ = _oos_e_is(conn, s["slug"])
        if oos is None and s["slug"] not in nel_book:
            continue
        escl = esclusione(conn, destinazione, s["slug"])
        u = ultima.get(s["slug"])
        out.append({"slug": s["slug"], "titolo": s["titolo"], "versione": s["versione"], "passo": s["passo"],
                    "catena": s["catena"], "stato": _stato(destinazione, s["slug"], bk, escl, u),
                    "micro": nel_book.get(s["slug"], {}).get("micro"),
                    "scalino": nel_book.get(s["slug"], {}).get("scalino"),
                    "deroga": nel_book.get(s["slug"], {}).get("deroga"),
                    "esclusione": escl if escl and escl["attiva"] else None,
                    "ultima_prova": u, "prove": sum(1 for p in tutte if p["slug"] == s["slug"]),
                    "simulazioni": simulazioni_con(conn, s["slug"], destinazione)})
    vl = impostazioni.ultima(conn, "verifica_live")
    return {"destinazione": destinazione, "stati": STATI,
            "book": ({"versione": bk["versione"], "prop": bk["corpo"]["prop"]} if destinazione == "prop" else
                     {"versione": bk["versione"], "conto": bk["corpo"]["conto"]}) if bk else None,
            "prova_possibile": destinazione == "prop" or not (vl is None or vl["corpo"].get("bozza")),
            "versioni": out}
