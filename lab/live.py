"""La prova d'ingresso live (09/12/2026, fase 7 del piano del live): una versione contro il portafoglio live in vigore,
con le soglie di verifica_live (non bozza) e del perimetro. Decisioni di Mario del 09/12/2026:

- **il t e i trade** sono quelli del perimetro per la destinazione live (IS e OOS): un solo t;
- **lo spessore dell'edge** sull'IS: guadagno lordo per trade >= edge_lordo_min_x_costo volte il costo (commissione
  vera + slippage del perimetro, lab/slippage.py), peggiori 12 mesi di fila >= la frazione dell'anno medio, anni e anni
  negativi;
- **il fuori campione** è l'OOS 2025-2026 con le soglie live del perimetro più il dal vivo della fase 3: l'ultimo
  stato dal vivo della versione deve essere fra quelli ammessi (di solito "buona": dopo il rodaggio). La riserva dal
  01/07/2026 delle strategie del book era già vista;
- **il bilancio di rischio** sul conto del portafoglio, con il portafoglio a size piena più la candidata: drawdown
  al 95° percentile in 12 mesi (percorsi a blocchi di 5 feriali, rovina_sim), giorno peggiore (il punto più basso
  dentro la giornata) e trade peggiore di ogni strategia, sugli OOS;
- **la robustezza** della fase 6 è informativa, come nel tab della versione;
- **il forward** non si misura finché non ci sono i conti (fase 2): lo dice un avviso.

Il P&L per micro usa il costo del micro di commissioni_base più lo slippage del perimetro, come la
fase 3: le commissioni del proprio broker il Lab non le conosce.
"""
from __future__ import annotations

import datetime as dt
import json
import statistics as st
import sys
from collections import defaultdict

import psycopg

from lab import catena, giudice, impostazioni, ingressi, robustezza, simulatore, slippage, strategie

SEED, PERCORSI = 20261209, 2000


class Rifiutata(strategie.Rifiutata):
    pass


def _rovina_sim():
    if str(giudice.GIUDICI) not in sys.path:
        sys.path.insert(0, str(giudice.GIUDICI))
    import rovina_sim
    return rovina_sim


# ---------------------------------------------------------------- i conti, puri

def edge(datati: list[tuple[str, float]], costo: float | list[float], e: dict, pesi: list[float] | None = None) -> dict:
    """Lo spessore dell'edge sull'IS: datati = (uscita, netto per contratto, con lo slippage). pesi: la quantità di
    ogni trade se la taglia è variabile (il costo del trade è costo x quantità)."""
    netto = [v for _, v in datati]
    if isinstance(costo, list):                  # commissione in percentuale: un costo per trade
        pagato = [c * w for c, w in zip(costo, pesi or [1.0] * len(netto))]
        lordo = sum(v + p for v, p in zip(netto, pagato)) / sum(pagato) if sum(pagato) > 0 else None
    elif pesi is None:
        lordo = st.mean(v + costo for v in netto) / costo if costo > 0 else None
    else:
        lordo = st.mean(v + costo * w for v, w in zip(netto, pesi)) / (costo * st.mean(pesi)) if costo > 0 and pesi else None
    mesi = defaultdict(float)
    anni = defaultdict(float)
    for q, v in datati:
        mesi[q[:7]] += v
        anni[q[:4]] += v
    m = []                                            # tutti i mesi di calendario fra il primo e l'ultimo, vuoti a 0
    if mesi:
        a, b = min(mesi), max(mesi)
        y, mm = int(a[:4]), int(a[5:7])
        while f"{y:04d}-{mm:02d}" <= b:
            m.append(mesi.get(f"{y:04d}-{mm:02d}", 0.0))
            y, mm = (y + 1, 1) if mm == 12 else (y, mm + 1)
    peggiori = min(sum(m[j:j + 12]) for j in range(len(m) - 11)) if len(m) >= 12 else None
    anno_medio = st.mean(anni.values()) if anni else 0.0
    soglia_12m = e["peggiori_12m_min_frazione_anno_medio"] * anno_medio
    neg = sum(v < 0 for v in anni.values())
    return {
        "lordo_x_costo": {"valore": lordo, "soglia": e["edge_lordo_min_x_costo"],
                          "passa": lordo is not None and lordo >= e["edge_lordo_min_x_costo"]},
        "peggiori_12m": {"valore": peggiori, "soglia": soglia_12m, "anno_medio": anno_medio,
                         "passa": peggiori is not None and peggiori >= soglia_12m},
        "anni": {"valore": len(anni), "soglia": e["anni_min"], "passa": len(anni) >= e["anni_min"]},
        "anni_negativi": {"valore": neg, "soglia": e["anni_negativi_max"], "passa": neg <= e["anni_negativi_max"]},
    }


def giorni(per_strategia: dict[str, list[tuple[str, float, float]]], micro: dict[str, float]) -> tuple[list, list]:
    """Il portafoglio giorno per giorno su tutti i feriali: per ogni giorno [(P&L, minimo dentro il trade)] a size,
    in ordine di uscita. per_strategia: slug -> [(uscita, P&L per micro, minimo per micro)]."""
    per_g = defaultdict(list)
    for s, tr in per_strategia.items():
        for q, p, g in tr:
            per_g[dt.date.fromisoformat(q[:10])].append((q, p * micro[s], g * micro[s]))
    if not per_g:
        return [], []
    lo, hi = min(per_g), max(per_g)
    cal = [lo + dt.timedelta(days=k) for k in range((hi - lo).days + 1) if (lo + dt.timedelta(days=k)).weekday() < 5]
    return cal, [[(p, g) for _, p, g in sorted(per_g.get(d, []))] for d in cal]


def rischio(gg: list, conto: float, r: dict, peggiori: dict[str, float], micro: dict[str, float]) -> dict:
    rv = _rovina_sim()
    percorsi = [rv.percorso_x1(idx, [rv.giorno(t) for t in gg], True)
                for idx in rv.percorsi(len(gg), PERCORSI, seed=SEED)] if gg else []
    dd = sorted(p[-1][1] for p in percorsi)
    dd95 = dd[round(0.95 * (len(dd) - 1))] if dd else None
    basso = min((rv.giorno(t)[1] for t in gg), default=None)
    tetto_dd = conto * r["dd_book_p95_12m_max_pct"] / 100
    tetto_g = conto * r["giorno_peggiore_book_max_pct"] / 100
    tetto_t = conto * r["trade_peggiore_max_pct"] / 100
    trade = {s: {"valore": peggiori[s] * micro[s], "soglia": -tetto_t, "passa": peggiori[s] * micro[s] >= -tetto_t}
             for s in peggiori}
    return {
        "dd_p95_12m": {"valore": dd95, "soglia": tetto_dd, "passa": dd95 is not None and dd95 <= tetto_dd},
        "giorno_peggiore": {"valore": basso, "soglia": -tetto_g, "passa": basso is not None and basso >= -tetto_g},
        "trade_peggiore": {"per_strategia": trade, "passa": all(x["passa"] for x in trade.values())},
        "conto": conto,
    }


# ---------------------------------------------------------------- dal Lab

def _per_micro(conn, rid: int, prop: dict, tick_di) -> tuple[list[tuple[str, float, float]], str | None]:
    """I trade di un report per 1 micro, al netto del costo del micro (con lo slippage del perimetro): (uscita, P&L,
    il punto più basso dentro il trade)."""
    rep = strategie.report(conn, rid)
    sett = rep["settings"]
    c_rep, c_mic, avv, _ = simulatore._costi(sett, prop, tick_di(slippage.simbolo(sett)))
    pct = slippage.percentuale(sett)
    punto = slippage._punto(sett) if pct is not None else None
    out = []
    for t in rep["trade"]:
        if not t["t_out"]:
            continue
        q = t["qta"] or 1
        p = (t["profitto"] / q + c_rep) / 10 - c_mic
        # il drawdown del report non ha la commissione in percentuale: la si toglie qui (il micro è un decimo)
        c_giu = c_mic + (slippage.commissione_percentuale(pct, t, punto) / 10 if pct is not None else 0.0)
        giu = min(0.0, p, ((t["drawdown"] or 0) / q) / 10 - c_giu) if t["drawdown"] is not None else min(0.0, p)
        w = slippage.peso(rep["settings"], q)          # taglia variabile: il trade pesa la sua quantità
        out.append((t["t_out"], p * w, giu * w))
    return sorted(out), avv


def _is_datati(conn, rid: int, tick_di) -> tuple[list[tuple[str, float]], float, list[float] | None]:
    """(datati, costo per contratto, pesi): con la taglia variabile i valori sono dei trade (per contratto x quantità)
    e `pesi` ha la quantità di ognuno, per scalare anche il costo; altrimenti pesi è None."""
    rep = strategie.report(conn, rid)
    sett = rep["settings"]
    ticks = tick_di(slippage.simbolo(sett))
    slip_agg, _ = slippage.da_aggiungere(sett, ticks)
    tr = sorted((t for t in rep["trade"] if t["t_out"]), key=lambda t: t["t_out"])
    pesi = [slippage.peso(sett, t["qta"]) for t in tr] if slippage.taglia_variabile(sett) else None
    w = pesi or [1.0] * len(tr)
    costo = (slippage.costo_vero(sett, ticks) if slippage.percentuale(sett) is None
             else [slippage.costo_vero(sett, ticks, t) for t in tr])
    return ([(t["t_out"], (t["profitto"] / (t["qta"] or 1) - slip_agg) * x) for t, x in zip(tr, w)], costo, pesi)


def ultimo_dal_vivo(conn, slug: str, destinazione: str) -> dict | None:
    """L'ultimo stato dal vivo della versione, solo se è nel book di una prop: una versione uscita dai book non ha più
    un dal vivo che si aggiorna, e il suo ultimo stato non vale. In più book, quello calcolato più di recente."""
    from lab import dal_vivo
    x = max((v for v in dal_vivo.elenco(conn, destinazione)["strategie"] if v["slug"] == slug and v.get("il")),
            key=lambda v: v["il"], default=None)
    if x is None or x["stato"] is None:
        return None
    return {"stato": x["stato"], "trade": x.get("dettagli", {}).get("trade") if x.get("dettagli") else None,
            "il": x.get("il"), "book_versione": x.get("book_versione"), "prop": x.get("prop")}


def frazione(vl: dict, scalino: int) -> float:
    f = vl["scalini"]["frazioni"]
    return f[min(scalino, len(f)) - 1]


def prova(conn: psycopg.Connection, slug: str, autore: str, micro: float = 1.0) -> dict:
    vl = impostazioni.ultima(conn, "verifica_live")
    if vl is None or vl["corpo"].get("bozza"):
        raise Rifiutata("verifica_live è una bozza: la prova d'ingresso live non si fa ancora")
    v = impostazioni.modello(conn, "verifica_live", vl["versione"]).model_dump()
    if micro <= 0:
        raise Rifiutata("micro della versione: maggiore di zero")
    with conn.transaction():
        strategie._lock(conn, slug)
        s = strategie.strategia(conn, slug)
        stt = strategie.stato(conn, slug)
        if stt["uccisa"]:
            raise Rifiutata(f"{slug} è uccisa: non entra da nessuna parte")
        if stt["ferma"]:
            raise Rifiutata(f"{slug} è ferma (replica in MultiCharts non ok: {', '.join(stt['ferma'])})")
        if (e := ingressi.esclusione(conn, "live", slug)) and e["attiva"]:
            raise Rifiutata(f"{slug} è esclusa dal live ({e['nota']}): riammettila prima")
        pf = impostazioni.ultima(conn, "portafoglio_live")
        pv = pf["versione"] if pf else 0
        voci = pf["corpo"]["strategie"] if pf else []
        if any(x["slug"] == slug for x in voci):
            raise Rifiutata(f"{slug} è già nel portafoglio live v{pv}")
        if conn.execute("SELECT 1 FROM ingresso WHERE destinazione = 'live' AND slug = %s AND book_versione = %s "
                        "AND NOT storico", (slug, pv)).fetchone():
            raise strategie.Doppione(f"{slug} ha già una prova d'ingresso live contro il portafoglio v{pv}: si "
                                     "riprova quando il portafoglio cambia")
        oos, is_ = ingressi._oos_e_is(conn, slug)
        if oos is None or is_ is None:
            raise Rifiutata(f"{slug}: servono l'IS e l'OOS giudicati validi")
        per_v, tick_di = simulatore.tick_perimetro(conn)
        soglia_oos = ingressi._soglia_oos(conn, per_v, oos, is_, tick_di, "live")
        if soglia_oos["mancano"]:
            raise Rifiutata(f"{slug}: IS e OOS non superano le soglie del perimetro v{per_v} per il live: "
                            + "; ".join(soglia_oos["mancano"]))
        cb = impostazioni.ultima(conn, "commissioni_base")
        if cb is None:
            raise Rifiutata("servono le commissioni_base (impostazione): il costo del micro viene da lì. Lancia lab.semina")
        prop = cb["corpo"]
        avvisi = []

        # 1. lo spessore dell'edge, sull'IS
        datati, costo, pesi = _is_datati(conn, is_, tick_di)
        ed = edge(datati, costo, v["edge"], pesi)
        ed["costo_per_trade"] = st.mean(costo) if isinstance(costo, list) else costo

        # 2. il fuori campione: il dal vivo della fase 3
        dv = ultimo_dal_vivo(conn, slug, v["dal_vivo"]["destinazione"])
        dal_vivo = {"ultimo": dv, "ammessi": v["dal_vivo"]["stati_ammessi"],
                    "passa": dv is not None and dv["stato"] in v["dal_vivo"]["stati_ammessi"]}

        # 3. il rischio: il portafoglio a size piena più la candidata, sugli OOS
        conto = pf["corpo"]["conto"] if pf else v["rischio"]["conto_min"]
        per_s, peggiori, mic, usati = {}, {}, {}, []
        for x in voci + [{"slug": slug, "micro": micro}]:
            o = ingressi._oos_e_is(conn, x["slug"])[0]
            if o is None:
                raise Rifiutata(f"il portafoglio ha {x['slug']}, che non ha un OOS")
            tr, avv = _per_micro(conn, o, prop, tick_di)
            if avv and avv not in avvisi:
                avvisi.append(avv)
            per_s[x["slug"]], mic[x["slug"]] = tr, float(x["micro"])
            peggiori[x["slug"]] = min((p for _, p, _ in tr), default=0.0)
            usati.append({"slug": x["slug"], "report_id": o, "micro": float(x["micro"])})
        cal, gg = giorni(per_s, mic)
        ri = rischio(gg, conto, v["rischio"], peggiori, mic)
        ri["giorni"] = len(cal)
        ri["dal"], ri["al"] = (str(cal[0]), str(cal[-1])) if cal else (None, None)

        # 4. la robustezza (informativa) e il forward (non misurabile)
        try:
            rb = robustezza.calcola(conn, slug)
            rob = {"passati": rb["passati"], "controlli": rb["controlli"], "esiti": rb["esiti"],
                   "dsr": rb["dsr"]["dsr"], "griglia": rb["griglia"] is not None}
        except robustezza.SenzaIS as e:
            rob = {"errore": str(e)}
        avvisi.append(f"forward (almeno {v['forward']['trade_min']} trade e {v['forward']['mesi_min']} mesi, replica "
                      "dell'esecuzione): non si misura finché non ci sono i conti (fase 2)")
        avvisi.append(f"costi fissi entro il {v['rischio']['costi_fissi_max_pct_anno']}% del conto l'anno: da "
                      "controllare a mano")
        if strategie.report(conn, oos, con_trade=False)["fonte"] == "motore":
            avvisi.append("OOS dal motore Python: il report definitivo è la replica in MultiCharts")

        controlli = {"edge": all(x["passa"] for k, x in ed.items() if isinstance(x, dict)),
                     "dal_vivo": dal_vivo["passa"],
                     "rischio": ri["dd_p95_12m"]["passa"] and ri["giorno_peggiore"]["passa"] and ri["trade_peggiore"]["passa"]}
        esito = "passa" if all(controlli.values()) else "non passa"
        metriche = {"controlli": controlli, "edge": ed, "dal_vivo": dal_vivo, "rischio": ri, "robustezza": rob,
                    "soglia_oos": soglia_oos, "portafoglio_versione": pv,
                    "scalino_iniziale": {"frazione": frazione(v, 1),
                                         "micro": max(1, round(micro * frazione(v, 1)))}}
        output = _testo(slug, esito, metriche, conto)
        sims = ingressi.simulazioni_con(conn, slug, "live")
        opzioni = {"micro": micro, "oos_report_id": oos, "is_report_id": is_, "portafoglio": usati,
                   "costi_da": f"commissioni_base v{cb['versione']}", "perimetro_versione": per_v}
        (iid,) = conn.execute(
            "INSERT INTO ingresso (destinazione, slug, book_versione, esito, via, micro, opzioni, metriche, avvisi, "
            "output, verifica_versione, prop_eval_versione, giudici, simulazioni_prima, autore) "
            "VALUES ('live',%s,%s,%s,NULL,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
            (slug, pv, esito, micro, json.dumps(opzioni), json.dumps(_pulisci(metriche)), json.dumps(avvisi), output,
             vl["versione"], None, json.dumps(giudice.sha_giudici()), sims, autore)).fetchone()
        catena.aggiungi(conn, s["catena"], "ingresso", {"idea": slug, "destinazione": "live", "ingresso_id": iid,
                                                       "book_versione": pv, "esito": esito})
    return ingressi.prova(conn, iid)


def _pulisci(x):
    if isinstance(x, float) and (x != x or x in (float("inf"), float("-inf"))):
        return None
    if isinstance(x, dict):
        return {k: _pulisci(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_pulisci(v) for v in x]
    return x


def _testo(slug: str, esito: str, m: dict, conto: float) -> str:
    usd = lambda x: "—" if x is None else f"{x:,.0f} $".replace(",", ".")
    sì = lambda b: "ok" if b else "NO"
    e, r, d = m["edge"], m["rischio"], m["dal_vivo"]
    t = [f"PROVA D'INGRESSO LIVE di {slug} contro il portafoglio v{m['portafoglio_versione']} (conto {usd(conto)}): "
         f"{esito.upper()}",
         f"  edge (IS)   lordo/costo {e['lordo_x_costo']['valore'] and round(e['lordo_x_costo']['valore'], 2)} "
         f"(>= {e['lordo_x_costo']['soglia']}) {sì(e['lordo_x_costo']['passa'])} · peggiori 12 mesi "
         f"{usd(e['peggiori_12m']['valore'])} (>= {usd(e['peggiori_12m']['soglia'])}) {sì(e['peggiori_12m']['passa'])}"
         f" · anni {e['anni']['valore']} {sì(e['anni']['passa'])} · negativi {e['anni_negativi']['valore']} "
         f"{sì(e['anni_negativi']['passa'])}",
         f"  dal vivo    {(d['ultimo'] or {}).get('stato') or 'nessuno'} (ammessi {', '.join(d['ammessi'])}) "
         f"{sì(d['passa'])}",
         f"  rischio     dd 95° 12 mesi {usd(r['dd_p95_12m']['valore'])} (<= {usd(r['dd_p95_12m']['soglia'])}) "
         f"{sì(r['dd_p95_12m']['passa'])} · giorno peggiore {usd(r['giorno_peggiore']['valore'])} "
         f"(>= {usd(r['giorno_peggiore']['soglia'])}) {sì(r['giorno_peggiore']['passa'])}"]
    for s_, x in r["trade_peggiore"]["per_strategia"].items():
        t.append(f"              trade peggiore {s_} {usd(x['valore'])} (>= {usd(x['soglia'])}) {sì(x['passa'])}")
    rb = m["robustezza"]
    if rb.get("passati") is not None:
        t.append(f"  robustezza  {rb['passati']} su {rb['controlli']} (informativa)")
    t.append(f"  scalino 1   {m['scalino_iniziale']['micro']} micro ({m['scalino_iniziale']['frazione']:.0%} della size)")
    return "\n".join(t)
