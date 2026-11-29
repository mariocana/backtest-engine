"""Giudizi e verdetti sul DB: le regole di `lab.py giudica` e `lab.py verbale` (multicharts/docs).

Due passi, come in lab.py:
1. `giudica` controlla le regole, fa girare il giudice (lab/giudice.py) e salva il GIUDIZIO;
2. `verbale` salva il VERDETTO: l'esito dello script, oppure invalido / sospeso (con nota), bug per lo s1.

Le regole, da cmd_giudica:
- la SPEC non è cambiata dopo un verdetto già dato: tutti i verdetti di una strategia sono sulla stessa
  versione della SPEC (e blocca_spec rifiuta una SPEC nuova dopo un verdetto: è una variante);
- il report non è più vecchio della SPEC (già al caricamento, fase 3);
- ordine delle fasi: is dopo s1 passato, oos dopo is passato, book dopo oos passato;
- l'OOS una volta sola: un OOS già giudicato (non invalido) non si rigiudica; un OOS invalido già visto
  o un OOS di una sorella nella famiglia rendono il verdetto asimmetrico (avviso);
- la via B usa la soglia t del massimo di k strategie a edge zero, con k il più alto fra quello
  dichiarato nella SPEC e le varianti IS della famiglia (radice e discendenti via `madre`): una variante
  è un insieme distinto di input della strategia nei report IS. Nel dubbio si conta di più;
- l'OOS via A confronta il DD con quello dell'IS passato;
- un preliminare NO rende il report invalido.
Una fase non passata chiude la strategia (cimitero): niente nuovi giudizi.
"""
from __future__ import annotations

import json

import psycopg

from lab import catena, giudice, impostazioni, strategie
from lab.strategie import Doppione, NonTrovata, Rifiutata

PRIMA = {"is": "s1", "oos": "is", "book": "oos"}
FASI = ("s1", "is", "oos")                        # il book è la fase 5b

# Chiavi del foglio Settings che non sono input della strategia: piattaforma (tutti i 121 report di
# multicharts le hanno), il report del motore, la finestra di trading (non è logica, cambia fra IS e OOS).
NON_INPUT = {
    "Strategy Currency", "Display Currency as", "Symbol Name", "Symbol Currency", "Initial Capital", "Commission",
    "Backtesting Assumptions", "Slippage", "Interest Rate", "Minimum Acceptable Rate of Return",
    "Degree of Risk Aversion of the Investor", "Number of Standard Deviations", "Compression", "Bar Magnifier",
    "Point Value", "Start Date", "End Date", "Backtesting Mode", "Ask Data Series", "Bid Data Series",
    "Automate Trading (H)", "Export Time", "Settings",
    "Fonte", "Finestra", "Contratti",
    "TradeStartEL", "TradeEndEL", "ShowLog",
}


def _norm(v) -> str:
    try:
        return repr(float(v))                          # '0.30' (MC) e '0.3' (motore) sono lo stesso input
    except (TypeError, ValueError):
        return str(v).strip().lower()


def firma_input(settings: dict) -> tuple:
    return tuple(sorted((k, _norm(v)) for k, v in settings.items() if k not in NON_INPUT))


def famiglia(conn: psycopg.Connection, slug: str) -> list[str]:
    """La radice (risalendo `madre`) e tutti i suoi discendenti."""
    radice = slug
    while True:
        r = conn.execute("SELECT madre FROM strategia WHERE slug = %s", (radice,)).fetchone()
        if r is None or r[0] is None:
            break
        radice = r[0]
    out, coda = [], [radice]
    while coda:
        s = coda.pop()
        out.append(s)
        coda += [r[0] for r in conn.execute("SELECT slug FROM strategia WHERE madre = %s", (s,))]
    return sorted(out)


def k_famiglia(conn: psycopg.Connection, slug: str, report_id: int) -> int:
    """Le varianti IS della famiglia: insiemi distinti di input nei report IS (di MC e del motore)."""
    firme = set()
    for s, settings in conn.execute("SELECT slug, settings FROM report WHERE fase = 'is' AND slug = ANY(%s)",
                                    (famiglia(conn, slug),)):
        firme.add((s, firma_input(settings)))
    (sett,) = conn.execute("SELECT settings FROM report WHERE id = %s", (report_id,)).fetchone()
    firme.add((slug, firma_input(sett)))
    return len(firme)


def _verdetti(conn: psycopg.Connection, slugs: list[str]) -> list[dict]:
    cols = ("id", "giudizio_id", "slug", "fase", "esito", "nota", "autore", "creato_il")
    return [dict(zip(cols, r)) for r in conn.execute(
        f"SELECT {', '.join(cols)} FROM verdetto WHERE slug = ANY(%s) ORDER BY id", (slugs,))]


def finale(conn: psycopg.Connection, slug: str, fase: str) -> dict | None:
    """Il passa / non passa di una fase (al più uno)."""
    return next((v for v in _verdetti(conn, [slug]) if v["fase"] == fase and v["esito"] in ("passa", "non passa")), None)


def chiusa(conn: psycopg.Connection, slug: str) -> dict | None:
    """Il verdetto che ha mandato la strategia al cimitero, se c'è."""
    return next((v for v in _verdetti(conn, [slug]) if v["esito"] == "non passa"), None)


def giudizio(conn: psycopg.Connection, giudizio_id: int) -> dict:
    cols = ("id", "slug", "fase", "report_id", "report_x10_id", "spec_versione", "pipeline_versione", "opzioni",
            "via", "k", "soglia_t", "esito_script", "metriche", "prelim", "avvisi", "output", "giudici", "autore",
            "creato_il")
    r = conn.execute(f"SELECT {', '.join(cols)} FROM giudizio WHERE id = %s", (giudizio_id,)).fetchone()
    if r is None:
        raise NonTrovata(f"nessun giudizio {giudizio_id}")
    d = dict(zip(cols, r))
    d["soglia_t"] = float(d["soglia_t"]) if d["soglia_t"] is not None else None
    d["creato_il"] = d["creato_il"].isoformat()
    d["verdetti"] = [dict(v, creato_il=v["creato_il"].isoformat()) for v in _verdetti(conn, [d["slug"]])
                     if v["giudizio_id"] == giudizio_id]
    return d


def elenco(conn: psycopg.Connection, slug: str) -> list[dict]:
    strategie.strategia(conn, slug)
    ids = [r[0] for r in conn.execute("SELECT id FROM giudizio WHERE slug = %s ORDER BY id", (slug,))]
    return [giudizio(conn, i) for i in ids]


def giudica(conn: psycopg.Connection, slug: str, fase: str, report_id: int, autore: str, *,
            report_x10_id: int | None = None, entrata: str | None = None, max_giorno: int | None = None,
            flat: bool = False) -> dict:
    if fase not in FASI:
        raise Rifiutata(f"la fase è una di {FASI}" + (" (il book arriva con la fase 5b)" if fase == "book" else ""))
    with conn.transaction():
        strategie._lock(conn, slug)
        s, ev = strategie._aperta(conn, slug, "un giudizio")
        if (c := chiusa(conn, slug)) is not None:
            raise Rifiutata(f"{slug} è al cimitero ({c['fase']}: non passa): niente nuovi giudizi. "
                            "Riaprirla è un'ipotesi nuova, con madre=")
        rep = strategie.report(conn, report_id, con_trade=False)
        if rep["slug"] != slug or rep["fase"] != fase:
            raise Rifiutata(f"il report {report_id} è un {rep['fase']} di {rep['slug']}, non un {fase} di {slug}")
        x10 = None
        if report_x10_id is not None:
            x10 = strategie.report(conn, report_x10_id, con_trade=False)
            if x10["slug"] != slug or x10["fase"] != "s1" or fase != "s1" or x10["spec_versione"] != rep["spec_versione"]:
                raise Rifiutata("il report x10 è uno s1 della stessa strategia e della stessa SPEC, solo per lo s1")
        avvisi = []

        # 1. la SPEC non è cambiata dopo un verdetto già dato
        altri = [v for v in _verdetti(conn, [slug]) if v["esito"] != "sospeso"]
        for v in altri:
            sv = giudizio(conn, v["giudizio_id"])["spec_versione"]
            if sv != rep["spec_versione"]:
                raise Rifiutata(f"la SPEC è cambiata dopo il verdetto {v['fase']} (SPEC v{sv}, questo report è su "
                                f"v{rep['spec_versione']}): è una variante, va in un'idea nuova con madre=")

        # 3. ordine delle fasi
        if fase in PRIMA and (finale(conn, slug, PRIMA[fase]) or {}).get("esito") != "passa":
            raise Rifiutata(f"{fase} richiede prima {PRIMA[fase]} con esito passa")
        if (f := finale(conn, slug, fase)) is not None:
            raise Doppione(f"{slug} ha già un verdetto {fase}: {f['esito']}")

        # 4. l'OOS una volta sola
        if fase == "oos":
            visti = [v for v in altri if v["fase"] == "oos"]
            if any(v["esito"] != "invalido" for v in visti):
                raise Doppione(f"l'OOS di {slug} è già stato giudicato: non si rigira")
            if visti:
                avvisi.append("OOS gia' visto in un run invalido: se passa, vale solo come prova dal vivo")
            sorelle = sorted({v["slug"] for v in _verdetti(conn, famiglia(conn, slug))
                              if v["fase"] == "oos" and v["slug"] != slug})
            if sorelle:
                avvisi.append("OOS gia' visto su strategie sorelle (%s): verdetto asimmetrico, fallire conta pieno, "
                              "passare vale solo come prova dal vivo" % ", ".join(sorelle))
        if rep["fonte"] == "motore":
            avvisi.append("report del motore Python: il report definitivo e' la replica in MultiCharts (replica, fase 5b)")

        # 5. il giudice
        spec = strategie.documento(conn, slug, "spec", rep["spec_versione"])["testo"]
        pp = impostazioni.ultima(conn, "pipeline_prop")
        pipe = impostazioni.modello(conn, "pipeline_prop", pp["versione"])
        dd_is = via_is = None
        if fase == "oos":
            gi = giudizio(conn, finale(conn, slug, "is")["giudizio_id"])
            dd_is, via_is = gi["metriche"].get("dd"), gi["via"]
        _, dati_rep = strategie.xlsx(conn, report_id)
        dati_x10 = strategie.xlsx(conn, report_x10_id)[1] if report_x10_id is not None else None
        kf = k_famiglia(conn, slug, report_id) if fase == "is" else 1
        try:
            r = giudice.giudica_report(fase, dati_rep, spec, pipe, k_famiglia=kf, dd_is=dd_is, via_is=via_is,
                                       x10=dati_x10, entrata=entrata, max_giorno=max_giorno, flat=flat,
                                       nome=rep["nome_file"], nome_x10=x10["nome_file"] if x10 else "report_x10.xlsx")
        except giudice.ErroreGiudizio as e:
            raise Rifiutata(str(e)) from None
        avvisi = avvisi + r["avvisi"]
        opzioni = {"entrata": entrata, "max_giorno": max_giorno, "flat": flat, "dd_is": dd_is, "via_is": via_is,
                   "k_famiglia": kf}
        (gid,) = conn.execute(
            "INSERT INTO giudizio (slug, fase, report_id, report_x10_id, spec_versione, pipeline_versione, opzioni, via, "
            "k, soglia_t, esito_script, metriche, prelim, avvisi, output, giudici, autore) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
            (slug, fase, report_id, report_x10_id, rep["spec_versione"], pp["versione"], json.dumps(opzioni),
             r["via"], r.get("k"), r.get("soglia_t"), r["esito_script"], json.dumps(r["metriche"]),
             json.dumps(r["prelim"]), json.dumps(avvisi), r["output"], json.dumps(giudice.sha_giudici()),
             autore)).fetchone()
        catena.aggiungi(conn, s["catena"], "giudizio", {"idea": slug, "giudizio_id": gid, "fase": fase,
                                                       "report_id": report_id, "esito_script": r["esito_script"]})
    return giudizio(conn, gid)


def verbale(conn: psycopg.Connection, giudizio_id: int, autore: str, esito: str | None = None,
            nota: str | None = None) -> dict:
    with conn.transaction():
        g = giudizio(conn, giudizio_id)
        strategie._lock(conn, g["slug"])
        s, _ = strategie._aperta(conn, g["slug"], "un verdetto")
        if any(v["esito"] != "sospeso" for v in g["verdetti"]):
            raise Doppione(f"il giudizio {giudizio_id} ha già un verdetto")
        if (f := finale(conn, g["slug"], g["fase"])) is not None:
            raise Doppione(f"{g['slug']} ha già un verdetto {g['fase']}: {f['esito']}")
        try:
            e = giudice.esito_verbale(g["fase"], g["esito_script"], g["prelim"], esito, nota)
        except giudice.ErroreGiudizio as err:
            raise Rifiutata(str(err)) from None
        conn.execute("INSERT INTO verdetto (giudizio_id, slug, fase, esito, nota, autore) VALUES (%s,%s,%s,%s,%s,%s)",
                     (giudizio_id, g["slug"], g["fase"], e, (nota or "").strip() or None, autore))
        catena.aggiungi(conn, s["catena"], "verdetto", {"idea": g["slug"], "giudizio_id": giudizio_id,
                                                       "fase": g["fase"], "esito": e})
    return giudizio(conn, giudizio_id)


def per_ruolo(g: dict, vede: bool) -> dict:
    """Chi scrive non vede i numeri: all'agente solo fase ed esito (avvisi e testo li portano, "t 0,26")."""
    if vede:
        return g
    return {k: g[k] for k in ("id", "slug", "fase", "spec_versione", "creato_il")} | {
        "verdetti": [{k: v[k] for k in ("fase", "esito", "creato_il")} for v in g["verdetti"]]}
