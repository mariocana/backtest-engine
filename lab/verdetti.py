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
import re

import psycopg

from lab import catena, giudice, impostazioni, strategie
from lab.strategie import Doppione, NonTrovata, Rifiutata

PRIMA = {"is": "s1", "oos": "is", "book": "oos"}
FASI = ("s1", "is", "oos")                        # il book ha la sua funzione: giudica_book
SOGLIA_REPLICA_TRADE, SOGLIA_REPLICA_NET = 0.90, 0.10      # lab.py: come la calibrazione di backtest-engine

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
    cols = ("id", "slug", "fase", "report_id", "report_x10_id", "spec_versione", "pipeline_versione",
            "prop_eval_versione", "opzioni",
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


def _regole_comuni(conn: psycopg.Connection, slug: str, fase: str, report_id: int):
    """Le regole che valgono per ogni fase. Dentro la transazione del chiamante."""
    strategie._lock(conn, slug)
    s, _ = strategie._aperta(conn, slug, "un giudizio")
    if (c := chiusa(conn, slug)) is not None:
        raise Rifiutata(f"{slug} è al cimitero ({c['fase']}: non passa): niente nuovi giudizi. "
                        "Riaprirla è un'ipotesi nuova, con madre=")
    rep = strategie.report(conn, report_id, con_trade=False)
    attesa = "oos" if fase == "book" else fase           # il book giudica l'OOS della candidata
    if rep["slug"] != slug or rep["fase"] != attesa:
        raise Rifiutata(f"il report {report_id} è un {rep['fase']} di {rep['slug']}, non un {attesa} di {slug}")
    # 1. la SPEC non è cambiata dopo un verdetto già dato
    altri = [v for v in _verdetti(conn, [slug]) if v["esito"] != "sospeso"]
    for v in altri:
        sv = giudizio(conn, v["giudizio_id"])["spec_versione"]
        if sv != rep["spec_versione"]:
            raise Rifiutata(f"la SPEC è cambiata dopo il verdetto {v['fase']} (SPEC v{sv}, questo report è su "
                            f"v{rep['spec_versione']}): è una variante, va in un'idea nuova con madre=")
    # 3. ordine delle fasi, e un verdetto per fase
    if fase in PRIMA and (finale(conn, slug, PRIMA[fase]) or {}).get("esito") != "passa":
        raise Rifiutata(f"{fase} richiede prima {PRIMA[fase]} con esito passa")
    if (f := finale(conn, slug, fase)) is not None:
        raise Doppione(f"{slug} ha già un verdetto {fase}: {f['esito']}")
    return s, rep, altri


def giudica(conn: psycopg.Connection, slug: str, fase: str, report_id: int, autore: str, *,
            report_x10_id: int | None = None, entrata: str | None = None, max_giorno: int | None = None,
            flat: bool = False) -> dict:
    if fase not in FASI:
        raise Rifiutata(f"la fase è una di {FASI}" + (": il book si giudica con giudica_book" if fase == "book" else ""))
    with conn.transaction():
        s, rep, altri = _regole_comuni(conn, slug, fase, report_id)
        x10 = None
        if report_x10_id is not None:
            x10 = strategie.report(conn, report_x10_id, con_trade=False)
            if x10["slug"] != slug or x10["fase"] != "s1" or fase != "s1" or x10["spec_versione"] != rep["spec_versione"]:
                raise Rifiutata("il report x10 è uno s1 della stessa strategia e della stessa SPEC, solo per lo s1")
        avvisi = []

        # 4. l'OOS una volta sola
        if fase == "oos":
            visti = [v for v in altri if v["fase"] == "oos"]
            if any(v["esito"] != "invalido" for v in visti):
                raise Doppione(f"l'OOS di {slug} è già stato giudicato: non si rigira")
            if visti:
                avvisi.append("OOS gia' visto in un run invalido: se passa, vale solo come prova dal vivo")
            fam = famiglia(conn, slug)
            sorelle = sorted({v["slug"] for v in _verdetti(conn, fam) if v["fase"] == "oos" and v["slug"] != slug}
                             | {r[0] for r in conn.execute("SELECT DISTINCT slug FROM report WHERE importato AND "
                                                           "fase = 'oos' AND slug = ANY(%s) AND slug <> %s", (fam, slug))})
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


def giudica_book(conn: psycopg.Connection, slug: str, report_id: int, micro: float, book: list[dict], autore: str,
                 dal: str | None = None, al: str | None = None) -> dict:
    """Fase 3b, il gate marginale: la candidata (l'OOS di questa strategia, a `micro`) alza il pass rate
    del book fuori campione? `book`: [{report_id, micro, costo_report?, costo_micro?}], gli OOS delle
    strategie del book di riferimento (lab.py giudica book --book ... --cand ...)."""
    if micro <= 0:
        raise Rifiutata("micro della candidata: maggiore di zero")
    with conn.transaction():
        s, rep, _ = _regole_comuni(conn, slug, "book", report_id)
        if not book:
            raise Rifiutata("book: serve almeno una strategia del book di riferimento (report OOS e micro)")
        parti, visti = [], set()
        for b in book:
            rb = strategie.report(conn, int(b["report_id"]), con_trade=False)
            if rb["fase"] != "oos" or rb["slug"] == slug or rb["id"] in visti or float(b["micro"]) <= 0:
                raise Rifiutata(f"book: il report {rb['id']} deve essere l'OOS di un'altra strategia, una volta, "
                                "con micro > 0")
            visti.add(rb["id"])
            parti.append((rb["nome_file"], strategie.xlsx(conn, rb["id"])[1], float(b["micro"]),
                          b.get("costo_report"), b.get("costo_micro")))
        pp, pe = impostazioni.ultima(conn, "pipeline_prop"), impostazioni.ultima(conn, "prop_eval")
        try:
            r = giudice.giudica_book((rep["nome_file"], strategie.xlsx(conn, report_id)[1], float(micro)), parti,
                                     impostazioni.modello(conn, "pipeline_prop", pp["versione"]), pe["corpo"], dal, al)
        except giudice.ErroreGiudizio as e:
            raise Rifiutata(str(e)) from None
        avvisi = []
        if r["script_dice"] != r["esito_script"]:
            avvisi.append(f"con le sue costanti gate_marginale direbbe {r['script_dice']}: le soglie di pipeline_prop "
                          f"v{pp['versione']} sono diverse da quelle del codice")
        if rep["fonte"] == "motore":
            avvisi.append("candidata dal motore Python: il report definitivo e' la replica in MultiCharts")
        opzioni = {"micro": micro, "book": book, "dal": dal, "al": al,
                   "prop": impostazioni.modello(conn, "pipeline_prop", pp["versione"]).gate_marginale.prop}
        (gid,) = conn.execute(
            "INSERT INTO giudizio (slug, fase, report_id, spec_versione, pipeline_versione, prop_eval_versione, opzioni, "
            "esito_script, metriche, prelim, avvisi, output, giudici, autore) "
            "VALUES (%s,'book',%s,%s,%s,%s,%s,%s,%s,'[]',%s,%s,%s,%s) RETURNING id",
            (slug, report_id, rep["spec_versione"], pp["versione"], pe["versione"], json.dumps(opzioni),
             r["esito_script"], json.dumps(r["metriche"]), json.dumps(avvisi), r["output"],
             json.dumps(giudice.sha_giudici()), autore)).fetchone()
        catena.aggiungi(conn, s["catena"], "giudizio", {"idea": slug, "giudizio_id": gid, "fase": "book",
                                                       "report_id": report_id, "esito_script": r["esito_script"]})
    return giudizio(conn, gid)


def replica(conn: psycopg.Connection, giudizio_id: int, report_mc_id: int, autore: str) -> dict:
    """lab.py replica: il report MultiCharts che replica una fase giudicata sul report del motore. Stessi
    trade (almeno il 90% di quelli di MC, per ora d'ingresso e lato) e stesso netto (entro il 10%), sui
    giorni coperti da tutti e due. Se no, la strategia si ferma finché non si capisce la differenza."""
    with conn.transaction():
        g = giudizio(conn, giudizio_id)
        strategie._lock(conn, g["slug"])
        s = strategie.strategia(conn, g["slug"])
        if not any(v["esito"] != "sospeso" for v in g["verdetti"]):
            raise Rifiutata(f"il giudizio {giudizio_id} non ha ancora un verdetto")
        rpy = strategie.report(conn, g["report_id"])
        if rpy["fonte"] != "motore":
            raise Rifiutata(f"il giudizio {giudizio_id} non viene dal motore: non c'è niente da replicare")
        rmc = strategie.report(conn, report_mc_id)
        if rmc["slug"] != g["slug"] or rmc["fase"] != rpy["fase"]:
            raise Rifiutata(f"il report {report_mc_id} non è un {rpy['fase']} di {g['slug']}")
        if rmc["fonte"] != "mc":
            raise Rifiutata(f"il report {report_mc_id} è del motore: la replica va fatta in MultiCharts")
        chiusi = lambda r: [t for t in r["trade"] if t["t_out"]]
        py, mc = chiusi(rpy), chiusi(rmc)
        if not mc:
            raise Rifiutata("nessun trade nel report MC")
        fine = min(py[-1]["t_out"], mc[-1]["t_out"])[:10] if py else mc[-1]["t_out"][:10]
        mc = [t for t in mc if t["t_out"][:10] <= fine]
        py = [t for t in py if t["t_out"][:10] <= fine]
        chiave = lambda t: (t["t_in"], t["lato"])
        ip, im = {chiave(t): t for t in py}, {chiave(t): t for t in mc}
        comuni = [x for x in im if x in ip]
        netto = lambda ts: sum((t["p_out"] - t["p_in"]) * t["lato"] * t["qta"] for t in ts)
        n_mc, n_py = netto(mc), netto(py)
        quota = len(comuni) / len(mc)
        scarto = (n_py - n_mc) / abs(n_mc) if n_mc else None
        ok = quota >= SOGLIA_REPLICA_TRADE and scarto is not None and abs(scarto) <= SOGLIA_REPLICA_NET
        testo = "\n".join([
            f"REPLICA {g['fase']} di {g['slug']} fino al {fine}",
            f"  motore: {rpy['nome_file']}", f"  MultiCharts: {rmc['nome_file']}",
            f"  trade MC {len(mc)}, motore {len(py)}, in comune {len(comuni)} ({100 * quota:.1f}% di MC; soglia "
            f"{100 * SOGLIA_REPLICA_TRADE:.0f}%)",
            f"  punti netti MC {n_mc:.2f}, motore {n_py:.2f}: scarto "
            + (f"{100 * scarto:+.1f}%" if scarto is not None else "non calcolabile (MC a zero)")
            + f" (soglia {100 * SOGLIA_REPLICA_NET:.0f}%)",
            "  ESITO: " + ("REPLICA OK: il verdetto del motore resta" if ok else
                           "REPLICA NON OK: la strategia si ferma finche' non si capisce la differenza")])
        (rid,) = conn.execute(
            "INSERT INTO replica (giudizio_id, slug, fase, report_mc_id, esito, trade_mc, trade_motore, in_comune, "
            "quota, scarto, testo, autore) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
            (giudizio_id, g["slug"], g["fase"], report_mc_id, "ok" if ok else "non ok", len(mc), len(py), len(comuni),
             quota, scarto, testo, autore)).fetchone()
        catena.aggiungi(conn, s["catena"], "replica", {"idea": g["slug"], "giudizio_id": giudizio_id, "fase": g["fase"],
                                                      "esito": "ok" if ok else "non ok"})
    return {"id": rid, "giudizio_id": giudizio_id, "fase": g["fase"], "esito": "ok" if ok else "non ok",
            "trade_mc": len(mc), "trade_motore": len(py), "in_comune": len(comuni), "quota": quota, "scarto": scarto,
            "testo": testo}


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


def preregistrazione(conn: psycopg.Connection, slug: str, spec_versione: int) -> dict:
    """Quello che stampava lab.py prereg: via e k dichiarati, le varianti IS già nella famiglia, il k che
    userà la via B e la sua soglia t. Gli avvisi non bloccano il blocco della SPEC: sono da leggere."""
    testo = strategie.documento(conn, slug, "spec", spec_versione)["testo"]
    info = giudice.leggi_spec(testo)
    fam = famiglia(conn, slug)
    firme = {(s, firma_input(sett)) for s, sett in conn.execute(
        "SELECT slug, settings FROM report WHERE fase = 'is' AND slug = ANY(%s)", (fam,))}
    ha_is = any(s == slug for s, _ in firme)
    k = max(info["k"], len(firme) + (0 if ha_is else 1))
    pp = impostazioni.modello(conn, "pipeline_prop")
    avvisi = []
    if not info["blocco"]:
        avvisi.append("manca il blocco '## Pre-registrazione' (via, k-varianti, attesa, kill, costi)")
    if not re.search(r"^\s*[-*]?\s*via:", testo, re.M | re.I):
        avvisi.append("manca la riga 'via:': si giudica come via A")
    if k > info["k"]:
        avvisi.append(f"k-varianti dichiarato {info['k']}, ma la famiglia ({', '.join(fam)}) ha già {len(firme)} "
                      f"varianti IS: la via B userà k = {k}")
    return {"via": info["via"], "k_dichiarato": info["k"], "varianti_is_famiglia": len(firme), "k": k,
            "soglia_t_via_b": round(max(pp.via_b.t_min, giudice.soglia_k(k)), 2), "famiglia": fam, "avvisi": avvisi}
