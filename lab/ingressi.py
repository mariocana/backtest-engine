"""Le destinazioni: dove gira una versione. Dal 17/12/2026 questo modulo serve solo il live.

La prop non ha più prove d'ingresso, stati delle versioni ed esclusioni: ogni prop ha il suo book (impostazione
`book`, una catena per prop) e Mario lo cambia da Simulatore → Prop. Le prove prop già scritte restano nella tabella
`ingresso` come storia (`prove` e `prova` le leggono ancora); niente se ne scrive di nuove.

Per il live (portafoglio, lab/live.py) resta lo schema di prima: ogni versione viva, con un OOS, ha uno stato suo,
calcolato e mai scritto a mano:

    esclusa      Mario l'ha esclusa per il live (con una nota; si riammette)
    attiva       è nel portafoglio live
    pronta       l'ultima prova d'ingresso, contro il portafoglio in vigore, passa
    non entra    l'ultima prova d'ingresso, contro il portafoglio in vigore, non passa
    da riprovare l'ultima prova è contro un portafoglio vecchio
    da provare   nessuna prova

Qui stanno anche gli arnesi che usano altri moduli: `_oos_e_is` (l'OOS e l'IS di riferimento di una versione),
`_misura_report` e `_soglia_oos` (le soglie del perimetro su IS e OOS, con lo slippage).
"""
from __future__ import annotations

import json

import psycopg

from lab import catena, impostazioni, slippage, strategie, verdetti
from lab.strategie import Doppione, NonTrovata, Rifiutata

DESTINAZIONI = ("prop", "live")
PROP_SENZA_PROVE = ("per la prop non ci sono più prove d'ingresso, stati delle versioni ed esclusioni (17/12/2026): "
                    "ogni prop ha il suo book, si cambia da Simulatore → Prop. Le prove di prima restano come storia")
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
    """misura.misura sui trade del report, per 1 contratto, con commissione vera e slippage del perimetro (slippage.py).
    tick_di: simbolo -> tick per lato (Perimetro.slippage)."""
    import misura
    rep = strategie.report(conn, rid)
    slip, _ = slippage.da_aggiungere(rep["settings"], tick_di(slippage.simbolo(rep["settings"])))
    tr = [t for t in rep["trade"] if t["t_out"]]
    # taglia variabile: il trade pesa la sua quantità (profitto e slippage di quei BTC), non 1 contratto (slippage.peso)
    dollari = [(t["profitto"] / (t["qta"] or 1) - slip) * slippage.peso(rep["settings"], t["qta"]) for t in tr]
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
    """Esclude una versione da una destinazione (o la riammette): una riga nuova, con la nota. Solo per il live."""
    _dest(destinazione)
    if destinazione == "prop":
        raise Rifiutata(PROP_SENZA_PROVE)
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
    """La prova d'ingresso live (lab/live.py). Per la prop non c'è più (17/12/2026): il book si cambia da Prop."""
    _dest(destinazione)
    if destinazione == "prop":
        raise Rifiutata(PROP_SENZA_PROVE)
    from lab import live
    return live.prova(conn, slug, autore, micro)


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
    """Le versioni vive con un OOS, ognuna con il suo stato per la destinazione, l'ultima prova e il contatore.
    Solo per il live: la prop non ha più stati delle versioni (17/12/2026)."""
    _dest(destinazione)
    if destinazione == "prop":
        raise Rifiutata(PROP_SENZA_PROVE)
    bk = impostazioni.ultima(conn, "portafoglio_live")
    nel_book = {v["slug"]: v for v in (bk["corpo"]["strategie"] if bk else [])}
    tutte = prove(conn, destinazione)
    ultima = {}
    for p in tutte:                                     # per id: l'ultima vince
        ultima[p["slug"]] = p
    out = []
    for s in strategie.elenco(conn):
        if s["catena"] == "prova" or (s["uccisa"] and s["slug"] not in nel_book):
            continue                                    # un'uccisa nel portafoglio resta in vista, per toglierla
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
            "book": {"versione": bk["versione"], "conto": bk["corpo"]["conto"]} if bk else None,
            "prova_possibile": not (vl is None or vl["corpo"].get("bozza")),
            "versioni": out}
