"""Giudizi e verdetti sul DB, con la pipeline generale (30/11/2026).

Due passi, come in lab.py:
1. `giudica` / `giudica_prop` controllano le regole, fanno girare il giudice (lab/giudice.py) e salvano il GIUDIZIO;
2. `verbale` salva il VERDETTO: l'esito dello script, oppure invalido / sospeso (con nota), bug per lo s1.

La COSTRUZIONE è una sola, senza destinazione e senza soglie di edge:
- s1, la meccanica: passa o bug (i controlli dello Stage 1);
- is dopo s1 passato, oos dopo is: valido se i preliminari tornano (simbolo, timeframe, date, costi);
- l'OOS una volta sola: un OOS già giudicato (non invalido) non si rigiudica; un OOS invalido già visto
  o un OOS di una sorella nella famiglia (anche dallo storico) rendono il verdetto asimmetrico (avviso);
- la SPEC non cambia dopo un verdetto (blocca_spec rifiuta una SPEC nuova: è una variante);
- un preliminare NO rende il report invalido.
Poi le VERIFICHE, una per destinazione, dopo l'OOS valido:
- prop (`giudica_prop`): passa da sola con la via A (gate IS e OOS di verifica_prop), oppure se alza il pass
  rate del book fuori campione (gate marginale) con il trade peggiore dell'IS entro il limite per micro;
- live: non ancora attiva (verifica_live è una bozza).
Dal 02/12/2026 nessun verdetto dà uno stato alla strategia: la costruzione finisce all'OOS, e la verifica prop
diventa la prova d'ingresso nel book del tab Prop.
Una verifica che non passa non manda al cimitero: una strategia la uccide solo Mario (strategie.uccidi).
I giudizi di prima (fase book, verdetti passa / non passa di is e oos) restano come sono stati scritti.
"""
from __future__ import annotations

import json
import re

import psycopg

from lab import catena, giudice, impostazioni, strategie
from lab.strategie import Doppione, NonTrovata, Rifiutata

PRIMA = {"is": "s1", "oos": "is", "prop": "oos"}
DEVE_ESSERE = {"s1": ("passa",), "is": ("valido", "passa"), "oos": ("valido", "passa")}   # passa: i verdetti di prima
FASI = ("s1", "is", "oos")                        # la costruzione; la verifica prop ha giudica_prop
FINALI = ("passa", "non passa", "valido")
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
    """Il verdetto definitivo di una fase (al più uno): passa, non passa, valido."""
    return next((v for v in _verdetti(conn, [slug]) if v["fase"] == fase and v["esito"] in FINALI), None)


def chiusa(conn: psycopg.Connection, slug: str) -> dict | None:
    """Il verdetto che con la pipeline di prima mandava la strategia al cimitero, se c'è. Con la pipeline
    generale nessun verdetto chiude una strategia: resta per leggere i giudizi di prima."""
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
    rep = strategie.report(conn, report_id, con_trade=False)
    attesa = "oos" if fase in ("book", "prop") else fase    # la verifica prop parte dall'OOS della strategia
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
    if fase in PRIMA and (finale(conn, slug, PRIMA[fase]) or {}).get("esito") not in DEVE_ESSERE[PRIMA[fase]]:
        raise Rifiutata(f"{fase} richiede prima {PRIMA[fase]} con esito {DEVE_ESSERE[PRIMA[fase]][0]}")
    if (f := finale(conn, slug, fase)) is not None:
        raise Doppione(f"{slug} ha già un verdetto {fase}: {f['esito']}")
    return s, rep, altri


def giudica(conn: psycopg.Connection, slug: str, fase: str, report_id: int, autore: str, *,
            report_x10_id: int | None = None, entrata: str | None = None, max_giorno: int | None = None,
            flat: bool = False) -> dict:
    if fase not in FASI:
        raise Rifiutata(f"la costruzione è {FASI}" + (": la verifica prop si giudica con giudica_prop"
                                                         if fase in ("book", "prop") else ""))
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

        # 5. il giudice: la costruzione, senza soglie di edge
        pp = impostazioni.ultima(conn, "pipeline")
        if pp is None:
            raise Rifiutata("nessuna pipeline: lancia prima lab.semina")
        _, dati_rep = strategie.xlsx(conn, report_id)
        dati_x10 = strategie.xlsx(conn, report_x10_id)[1] if report_x10_id is not None else None
        try:
            r = giudice.giudica_costruzione(fase, dati_rep, x10=dati_x10, entrata=entrata, max_giorno=max_giorno,
                                            flat=flat, nome=rep["nome_file"],
                                            nome_x10=x10["nome_file"] if x10 else "report_x10.xlsx")
        except giudice.ErroreGiudizio as e:
            raise Rifiutata(str(e)) from None
        avvisi = avvisi + r["avvisi"]
        opzioni = {"entrata": entrata, "max_giorno": max_giorno, "flat": flat}
        (gid,) = conn.execute(
            "INSERT INTO giudizio (slug, fase, report_id, report_x10_id, spec_versione, pipeline_versione, pipeline_tipo, "
            "opzioni, esito_script, metriche, prelim, avvisi, output, giudici, autore) "
            "VALUES (%s,%s,%s,%s,%s,%s,'pipeline',%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
            (slug, fase, report_id, report_x10_id, rep["spec_versione"], pp["versione"], json.dumps(opzioni),
             r["esito_script"], json.dumps(r["metriche"]), json.dumps(r["prelim"]), json.dumps(avvisi), r["output"],
             json.dumps(giudice.sha_giudici()), autore)).fetchone()
        catena.aggiungi(conn, s["catena"], "giudizio", {"idea": slug, "giudizio_id": gid, "fase": fase,
                                                       "report_id": report_id, "esito_script": r["esito_script"]})
    return giudizio(conn, gid)


def giudica_prop(conn: psycopg.Connection, slug: str, report_id: int, micro: float, book: list[dict], autore: str,
                 dal: str | None = None, al: str | None = None) -> dict:
    """La verifica prop, dopo l'OOS valido: passa da sola con la via A (gate IS e OOS di verifica_prop), oppure
    se la strategia (il suo OOS, a `micro`) alza il pass rate del book fuori campione, con il trade peggiore
    dell'IS entro il limite per micro. `book`: [{report_id, micro, costo_report?, costo_micro?}], gli OOS delle
    strategie del book di riferimento; vuoto = solo la via A. Non passa: la strategia resta (la uccide Mario)."""
    if micro <= 0:
        raise Rifiutata("micro della strategia: maggiore di zero")
    with conn.transaction():
        s, rep, _ = _regole_comuni(conn, slug, "prop", report_id)
        g_oos = giudizio(conn, finale(conn, slug, "oos")["giudizio_id"])
        if g_oos["report_id"] != report_id:
            raise Rifiutata(f"il report {report_id} non è l'OOS giudicato di {slug} (è il {g_oos['report_id']})")
        g_is = giudizio(conn, finale(conn, slug, "is")["giudizio_id"])
        parti, visti = [], set()
        for b in book:
            rb = strategie.report(conn, int(b["report_id"]), con_trade=False)
            if rb["fase"] != "oos" or rb["slug"] == slug or rb["id"] in visti or float(b["micro"]) <= 0:
                raise Rifiutata(f"book: il report {rb['id']} deve essere l'OOS di un'altra strategia, una volta, "
                                "con micro > 0")
            visti.add(rb["id"])
            parti.append((rb["nome_file"], strategie.xlsx(conn, rb["id"])[1], float(b["micro"]),
                          b.get("costo_report"), b.get("costo_micro")))
        vp, pe = impostazioni.ultima(conn, "verifica_prop"), impostazioni.ultima(conn, "prop_eval")
        if vp is None or pe is None:
            raise Rifiutata("nessuna verifica_prop o prop_eval: lancia prima lab.semina")
        modello = impostazioni.modello(conn, "verifica_prop", vp["versione"])
        try:
            r = giudice.giudica_prop(strategie.xlsx(conn, g_is["report_id"]),
                                     (rep["nome_file"], strategie.xlsx(conn, report_id)[1], float(micro)),
                                     parti, modello, pe["corpo"], dal, al)
        except giudice.ErroreGiudizio as e:
            raise Rifiutata(str(e)) from None
        avvisi = []
        if r["script_dice"] is not None and r["script_dice"] != r["metriche"]["book_esito"]:
            avvisi.append(f"con le sue costanti gate_marginale direbbe {r['script_dice']}: le soglie di verifica_prop "
                          f"v{vp['versione']} sono diverse da quelle del codice")
        if rep["fonte"] == "motore":
            avvisi.append("OOS dal motore Python: il report definitivo e' la replica in MultiCharts")
        opzioni = {"micro": micro, "book": book, "dal": dal, "al": al, "prop": modello.gate_marginale.prop,
                   "is_report_id": g_is["report_id"]}
        (gid,) = conn.execute(
            "INSERT INTO giudizio (slug, fase, report_id, spec_versione, pipeline_versione, pipeline_tipo, "
            "prop_eval_versione, opzioni, via, esito_script, metriche, prelim, avvisi, output, giudici, autore) "
            "VALUES (%s,'prop',%s,%s,%s,'verifica_prop',%s,%s,%s,%s,%s,'[]',%s,%s,%s,%s) RETURNING id",
            (slug, report_id, rep["spec_versione"], vp["versione"], pe["versione"], json.dumps(opzioni), r["via"],
             r["esito_script"], json.dumps(r["metriche"]), json.dumps(avvisi), r["output"],
             json.dumps(giudice.sha_giudici()), autore)).fetchone()
        catena.aggiungi(conn, s["catena"], "giudizio", {"idea": slug, "giudizio_id": gid, "fase": "prop",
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
        corpo = {"idea": g["slug"], "giudizio_id": giudizio_id, "fase": g["fase"], "esito": e}
        if g["fase"] == "prop" and e == "passa":
            corpo["via"] = g["via"]                      # book: alza il pass rate del book; A: da sola
        catena.aggiungi(conn, s["catena"], "verdetto", corpo)
    return giudizio(conn, giudizio_id)


def per_ruolo(g: dict, vede: bool) -> dict:
    """Chi scrive non vede i numeri: all'agente solo fase ed esito (avvisi e testo li portano, "t 0,26")."""
    if vede:
        return g
    return {k: g[k] for k in ("id", "slug", "fase", "spec_versione", "creato_il")} | {
        "verdetti": [{k: v[k] for k in ("fase", "esito", "creato_il")} for v in g["verdetti"]]}


def preregistrazione(conn: psycopg.Connection, slug: str, spec_versione: int) -> dict:
    """Al blocco della SPEC: la famiglia e quante varianti IS ha già. Nessun gate lo usa più (la soglia t della
    via B non c'è: decide il book), ma dice quante prove sono già state fatte sulla stessa idea: chi legge la
    verifica lo deve sapere. Gli avvisi non bloccano il blocco della SPEC: sono da leggere."""
    testo = strategie.documento(conn, slug, "spec", spec_versione)["testo"]
    info = giudice.leggi_spec(testo)
    fam = famiglia(conn, slug)
    firme = {(s, firma_input(sett)) for s, sett in conn.execute(
        "SELECT slug, settings FROM report WHERE fase = 'is' AND slug = ANY(%s)", (fam,))}
    ha_is = any(s == slug for s, _ in firme)
    avvisi = []
    if not info["blocco"]:
        avvisi.append("manca il blocco '## Pre-registrazione' (attesa, costi)")
    if re.search(r"^\s*[-*]?\s*via:", testo, re.M | re.I):
        avvisi.append("la riga 'via:' non conta più: la costruzione non ha soglie di edge, e la verifica prop passa "
                      "con la via A oppure con il book")
    return {"famiglia": fam, "varianti_is_famiglia": len(firme), "k": len(firme) + (0 if ha_is else 1),
            "k_dichiarato": info["k"], "avvisi": avvisi}
