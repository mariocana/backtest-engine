"""I trade reali di un conto (10/12/2026, PIANO-LIVE fase 2): i fill che la sentinella ricava dalle foto del
connettore (righe `fill` del diario in `sentinella_riga`), attribuiti alle strategie del conto con il modello in
avanti (fase 1). Si calcola alla lettura, senza tabelle: il passato del modello può cambiare (lo dice il giro) e
la risposta dice quale giro di ogni modello ha usato.

**L'attribuzione** (decisione a, 09/12): un conto ha un solo netto per mercato, e le strategie del book su NQ
possono entrare e uscire nella stessa barra. Per ogni fill (la quantità cambiata, in micro: MNQ 1, NQ 10) si
cercano gli eventi del modello (ingresso o uscita di un trade, con i micro della strategia nel conto alla versione
in vigore all'ora del fill) sullo stesso mercato, con la finestra della barra che si sovrappone al tempo del fill:
- un solo insieme minimo di eventi che fa esattamente la quantità: **attribuito** (anche a più strategie insieme);
- più insiemi possibili, o eventi vicini che non tornano: **da verificare**;
- nessun evento: **non attribuito** (un trade a mano, o il modello diverso dal conto);
- fill dopo l'ultimo giorno calcolato dal modello: **in attesa del modello** (arriva con il giro di domani);
- solo strategie senza modello su quel mercato (non nel book): **senza modello**.
Gli eventi del modello rimasti senza fill sono **annullati** (due strategie in versi opposti nello stesso momento:
il conto non si muove, la misura del 09/12 dice l'1-2% dei cambi), **non visti** (la sentinella era ferma) o
**mancati** (il modello l'ha fatto, il conto no). I prezzi non decidono niente.

**I prezzi** sono stime: un ingresso dal prezzo medio dopo il fill; un'uscita dal saldo chiuso (equity meno aperti)
più la commissione del micro della prop, e solo se nella stessa foto è cambiato un solo simbolo. Per il confronto
con il modello si usano i punti del trade (uscita meno ingresso): il continuo del modello è aggiustato a ogni
rollover, i punti no.

**Limiti:** la posizione che il modello tiene ancora aperta alla fine del suo ultimo giorno non è un evento (le
strategie del book sono intraday: succede solo nei giorni con la chiusura diversa).

**Differenze attese:** VaultBreak v8 in MultiCharts tiene la posizione oltre la fine di una sessione corta (8 trade
su 1.607 dal 2020): il motore chiude a fine sessione, e quei trade escono come uscite diverse.
"""
from __future__ import annotations

import bisect
import datetime as dt
import itertools
import re
from zoneinfo import ZoneInfo

import psycopg

from lab import impostazioni, slippage
from lab.strategie import NonTrovata

CT = ZoneInfo("America/Chicago")
UTC = dt.timezone.utc
TOLLERANZA = dt.timedelta(minutes=2)        # attorno alla barra del modello
INCERTO_S = 120                             # due foto più lontane di così: il momento del fill è incerto
BUCO_S = 300                                # due foto del diario più lontane di così: la sentinella era ferma
MAX_EVENTI = 8                              # eventi candidati per un fill: oltre, da verificare
SALDO_S = 300                               # dopo un'uscita: entro quanto cercare la foto con il saldo aggiornato
# radice del simbolo -> (mercato del modello, micro per contratto)
RADICI = {"MNQ": ("NQ", 1), "NQ": ("NQ", 10), "MES": ("ES", 1), "ES": ("ES", 10),
          "MGC": ("GC", 1), "GC": ("GC", 10), "MCL": ("CL", 1), "CL": ("CL", 10)}
MICRO_DI = {"NQ": "MNQ", "ES": "MES", "GC": "MGC", "CL": "MCL"}
_SIMBOLO = re.compile(r"^([A-Z]+?)[FGHJKMNQUVXZ]\d{1,2}$")


def radice(simbolo: str) -> tuple[str, int] | None:
    """MNQZ26, MNQZ6, MNQZ26.CME -> ("NQ", 1). None se non è un mercato del Lab."""
    s = simbolo.strip().upper().split(".")[0].split(" ")[0]
    m = _SIMBOLO.match(s)
    return RADICI.get(m.group(1) if m else s)


def _mese(simbolo: str) -> str | None:
    m = re.search(r"[FGHJKMNQUVXZ]\d{1,2}$", simbolo.strip().upper().split(".")[0].split(" ")[0])
    return m.group(0) if m else None


def senza_doppioni(righe: list) -> list:
    """MultiCharts con la mappatura dei simboli scrive la stessa posizione due volte (MNQH27 del broker e NQH27 del
    grafico, 14/12/2026), e una sentinella vecchia ne ricava due fill nello stesso istante. Il fill dell'intero
    con lo stesso micro, mese, quantità e prezzi medi nella stessa foto è un doppione: si toglie, e il micro conta
    un simbolo cambiato in meno. Le sentinelle aggiornate tolgono il doppione già dalla foto (formato.doppioni)."""
    fill = [(i, r[2]) for i, r in enumerate(righe) if r[0] == "fill"]
    via: set[int] = set()
    meno: dict[int, int] = {}
    for i, d in fill:
        ri = radice(d["simbolo"])
        if ri is None or ri[1] != 10:
            continue
        for j, e in fill:
            rj = radice(e["simbolo"])
            if (j != i and j not in via and rj == (ri[0], 1) and righe[j][1] == righe[i][1]
                    and e.get("account") == d.get("account") and _mese(e["simbolo"]) == _mese(d["simbolo"])
                    and all(e.get(k) == d.get(k) for k in ("qta_prima", "qta_dopo", "prezzo_medio_prima", "prezzo_medio_dopo"))):
                via.add(i)
                meno[j] = meno.get(j, 0) + 1
                break
    out = []
    for i, r in enumerate(righe):
        if i in via:
            continue
        if i in meno:
            d = dict(r[2])
            d["simboli_cambiati"] = max(1, (d.get("simboli_cambiati") or 1) - meno[i])
            r = (r[0], r[1], d, *r[3:])
        out.append(r)
    return out


def _pnl_posizioni(posizioni: list | None) -> float:
    """Il P&L aperto delle posizioni di una foto, con il doppione di MultiCharts (senza_doppioni) contato una volta."""
    visti, tot = set(), 0.0
    for p in posizioni or []:
        r = radice(str(p.get("simbolo") or ""))
        k = (r[0] if r else p.get("simbolo"), _mese(str(p.get("simbolo") or "")), p.get("qta"), p.get("prezzo_medio"),
             p.get("pnl_aperto"))
        if k not in visti:
            visti.add(k)
            tot += float(p.get("pnl_aperto") or 0)
    return tot


def saldo_aggiornato(d: dict) -> bool:
    """MultiCharts toglie la posizione chiusa una riga prima di passarne il guadagno al saldo (14/12/2026, Paper
    Trader: posizioni vuote e P&L aperto del conto ancora −291): in quella riga equity − aperti è il saldo di
    prima. Il saldo è aggiornato se il P&L aperto del conto torna con quello delle posizioni."""
    if d.get("pnl_aperto") is None:
        return True
    pnl = float(d["pnl_aperto"])
    return abs(pnl - _pnl_posizioni(d.get("posizioni"))) <= max(5.0, 0.05 * abs(pnl))


def saldo_dopo(foto: list[tuple[dt.datetime, dict]], ts: dt.datetime, saldo: float | None) -> float | None:
    """Il saldo chiuso dopo un'uscita. `foto`: le foto dall'ora del fill fino al fill dopo (al più SALDO_S). Se la
    foto del fill ha il saldo vecchio, quello della prima foto dopo con il saldo aggiornato; se non c'è, None (il
    prezzo non si stima). Senza la foto del fill (diari vecchi) resta quello del fill."""
    al_fill = [d for t, d in foto if t == ts]
    if not al_fill or saldo_aggiornato(al_fill[-1]):
        return saldo
    for t, d in foto:
        if t > ts and d.get("equity") is not None and saldo_aggiornato(d):
            return round(float(d["equity"]) - float(d.get("pnl_aperto") or 0), 2)
    return None


def _utc(t: dt.datetime) -> dt.datetime:
    """Le ore del modello sono di Chicago, senza fuso."""
    return t.replace(tzinfo=CT).astimezone(UTC) if t.tzinfo is None else t.astimezone(UTC)


def _versioni(conn: psycopg.Connection, cid: str) -> list[tuple[dt.datetime, dict]]:
    v = conn.execute("SELECT creata_il, corpo FROM conto_versione WHERE conto = %s ORDER BY n", (cid,)).fetchall()
    if not v:
        raise NonTrovata(f"nessun conto {cid!r}")
    return v


def _in_vigore(versioni: list[tuple[dt.datetime, dict]], t: dt.datetime) -> dict:
    corpo = versioni[0][1]
    for quando, c in versioni:
        if quando <= t:
            corpo = c
    return corpo


def _comm_lato(conn: psycopg.Connection, corpo: dict, mercato: str) -> float | None:
    """La commissione di un lato per 1 micro, dalla prop del conto (alla versione di prop_eval dell'apertura)."""
    if not corpo.get("prop"):
        return None
    pe = (impostazioni.versione(conn, "prop_eval", corpo["prop_eval_versione"]) if corpo.get("prop_eval_versione")
          else impostazioni.ultima(conn, "prop_eval"))
    p = (pe or {}).get("corpo", {}).get("programmi", {}).get(corpo["prop"])
    if not p:
        return None
    if p.get("comm_micro_rt") is None:
        return None
    return slippage.micro_del_programma(p, mercato)[0] / 2     # il saldo paga la commissione vera, non il tick


def _modelli(conn: psycopg.Connection, slugs: list[str]) -> dict[str, list[dict]]:
    """Per strategia: i suoi modelli con l'ultimo giro buono e i suoi trade. Per ogni ingresso nel book (slug, dal)
    solo il python più nuovo: quello vecchio resta nella tabella con l'ultimo giro fermo, e conterebbe due volte."""
    out: dict[str, list[dict]] = {}
    for mid, slug, dal, motore in conn.execute(
            "SELECT DISTINCT ON (slug, dal) id, slug, dal, motore FROM modello WHERE slug = ANY(%s) AND tipo = 'book' "
            "ORDER BY slug, dal, codice_versione DESC, id DESC", (slugs,)):
        g = conn.execute("SELECT id, al, fino FROM modello_giro WHERE modello_id = %s AND esito <> 'errore' "
                         "ORDER BY id DESC LIMIT 1", (mid,)).fetchone()
        if g is None or g[1] is None:
            continue
        trade = conn.execute("SELECT n, lato, qta, t_in, p_in, t_out, p_out, punti FROM modello_trade "
                             "WHERE giro_id = %s ORDER BY n", (g[0],)).fetchall()
        tf = motore.get("tf")
        out.setdefault(slug, []).append({
            "modello_id": mid, "giro_id": g[0], "al": g[1], "dal": dal, "mercato": motore["simbolo"],
            "tf": int(tf[0] if isinstance(tf, list) else tf), "punto": float(motore.get("punto") or 0),
            "chiuso": g[2] is not None,
            "trade": [dict(zip(("n", "lato", "qta", "t_in", "p_in", "t_out", "p_out", "punti"), r)) for r in trade]})
    return out


def _fine_modello(al: dt.date) -> dt.datetime:
    """Il modello calcolato fino al giorno `al` copre fino alla fine della sua sessione: le 16:00 di Chicago."""
    return dt.datetime.combine(al, dt.time(16, 0), CT).astimezone(UTC)


def _prezzo(f: dict, comm_lato: float | None, punto_micro: float) -> tuple[float | None, bool]:
    """(prezzo stimato del fill, stimato dal saldo). Per un'inversione è il prezzo della parte che apre."""
    qp, qd = float(f["qta_prima"]), float(f["qta_dopo"])
    pp, pd = f.get("prezzo_medio_prima"), f.get("prezzo_medio_dopo")
    if qd and (qp == 0 or (qp * qd > 0 and abs(qd) > abs(qp))):              # apre o aumenta
        if pd is None:
            return None, False
        return round((pd * abs(qd) - (pp or 0) * abs(qp)) / (abs(qd) - abs(qp)), 4), False
    if qp * qd < 0:                                                         # inversione: la parte che apre
        return (None if pd is None else round(pd, 4)), False
    # riduce o chiude: dal saldo chiuso, se nella foto è cambiato solo questo simbolo
    chiusi = abs(qp) - abs(qd)
    if ((f.get("simboli_cambiati") or 1) != 1 or pp is None or not punto_micro or chiusi <= 0
            or f.get("saldo_chiuso_dopo") is None or f.get("saldo_chiuso_prima") is None):
        return None, True
    reale = f["saldo_chiuso_dopo"] - f["saldo_chiuso_prima"] + (comm_lato or 0) * chiusi * f.get("_fattore", 1)
    return round(pp + (1 if qp > 0 else -1) * reale / (chiusi * punto_micro * f.get("_fattore", 1)), 4), True


def _righe_con_saldo(conn: psycopg.Connection, cid: str) -> list:
    """I fill (e le posizioni iniziali) di un conto senza i doppioni, con il saldo chiuso dopo ogni uscita corretto
    con la foto che lo ha aggiornato. È la base di `calcola` (i trade del modello) e di `dal_saldo` (i numeri del
    conto live): un solo modo di leggere i fill."""
    righe = conn.execute("SELECT tipo, ts, dati, seq FROM sentinella_riga WHERE conto = %s AND tipo IN "
                         "('fill', 'posizioni_iniziali') ORDER BY ts, seq NULLS FIRST, riga", (cid,)).fetchall()
    righe = senza_doppioni(righe)
    ore_fill = sorted({ts for tipo, ts, _, _ in righe if tipo == "fill"})
    for i, (tipo, ts, d, seq) in enumerate(righe):
        if tipo != "fill" or not d.get("qta_prima") or float(d["qta_prima"]) * float(d.get("qta_dopo") or 0) < 0:
            continue                                      # solo le uscite (chiusure e riduzioni) usano il saldo
        dopo = next((t for t in ore_fill if t > ts), None)
        fino = min(ts + dt.timedelta(seconds=SALDO_S), dopo - dt.timedelta(microseconds=1)) if dopo else ts + dt.timedelta(seconds=SALDO_S)
        foto_dopo = conn.execute("SELECT ts, dati FROM sentinella_riga WHERE conto = %s AND tipo = 'foto' AND ts >= %s "
                                 "AND ts <= %s ORDER BY ts, seq NULLS FIRST, riga", (cid, ts, fino)).fetchall()
        nuovo = saldo_dopo(foto_dopo, ts, d.get("saldo_chiuso_dopo"))
        if nuovo != d.get("saldo_chiuso_dopo"):
            righe[i] = (tipo, ts, d | {"saldo_chiuso_dopo": nuovo}, seq)
    return righe


def calcola(conn: psycopg.Connection, cid: str) -> dict:
    versioni = _versioni(conn, cid)
    slugs = sorted({v["slug"] for _, c in versioni for v in c["strategie"]})
    modelli = _modelli(conn, slugs)
    senza = [s for s in slugs if s not in modelli]
    foto = [t.astimezone(UTC) for (t,) in conn.execute(
        "SELECT ts FROM sentinella_riga WHERE conto = %s AND tipo IN ('fill', 'posizioni_iniziali', 'foto') ORDER BY ts",
        (cid,))]                                          # solo le ore: le foto sono tante, i loro dati non servono
    righe = _righe_con_saldo(conn, cid)
    primo, ultimo = (foto[0], foto[-1]) if foto else (None, None)

    # ------------------------------------------------ gli eventi del modello, in micro, con la finestra della barra
    eventi: list[dict] = []
    fine_per_mercato: dict[str, dt.datetime] = {}
    for slug, ms in modelli.items():
        for m in ms:
            fine = _fine_modello(m["al"])
            if not m["chiuso"]:                 # uscito dal book: i suoi trade valgono, ma non ferma l'orizzonte
                fine_per_mercato[m["mercato"]] = min(fine_per_mercato.get(m["mercato"], fine), fine)
            barra = dt.timedelta(minutes=m["tf"])
            for t in m["trade"]:
                for lato_ev, quando, prezzo, segno in (("ingresso", t["t_in"], t["p_in"], 1), ("uscita", t["t_out"], t["p_out"], -1)):
                    u = _utc(quando)
                    micro = next((v["micro"] for v in _in_vigore(versioni, u)["strategie"] if v["slug"] == slug), None)
                    if micro is None:
                        continue                                  # in quel momento la strategia non era nel conto
                    eventi.append({"slug": slug, "modello_id": m["modello_id"], "giro_id": m["giro_id"], "n": t["n"],
                                   "evento": lato_ev, "mercato": m["mercato"], "t": u,
                                   "da": u - barra - TOLLERANZA, "a": u + TOLLERANZA,
                                   "delta": segno * t["lato"] * t["qta"] * micro, "usato": None})
    eventi.sort(key=lambda e: e["t"])
    if primo is not None:
        eventi = [e for e in eventi if e["a"] >= primo and e["da"] <= ultimo]
    else:
        eventi = []

    # ------------------------------------------------ i fill
    out_fill: list[dict] = []
    for tipo, ts, d, _ in righe:
        ts = ts.astimezone(UTC)
        if tipo == "posizioni_iniziali":
            out_fill.append({"ts": ts.isoformat(), "tipo": "iniziali", "esito": "aperte all'avvio",
                             "posizioni": d.get("posizioni"), "strategie": []})
            continue
        if tipo != "fill":
            continue
        r = radice(d["simbolo"])
        voce = {"ts": ts.isoformat(), "tipo": "fill", "simbolo": d["simbolo"], "qta_prima": d["qta_prima"],
                "qta_dopo": d["qta_dopo"], "strategie": [], "candidati": []}
        if r is None:
            out_fill.append(voce | {"esito": "non attribuito", "motivo": "simbolo non di un mercato del Lab"})
            continue
        mercato, fattore = r
        delta = round((float(d["qta_dopo"]) - float(d["qta_prima"])) * fattore, 6)
        corpo = _in_vigore(versioni, ts)
        punto_micro = next((m["punto"] for ms in modelli.values() for m in ms if m["mercato"] == mercato), 0) / 10
        prezzo, stimato = _prezzo(d | {"_fattore": fattore}, _comm_lato(conn, corpo, mercato), punto_micro)
        prima = dt.datetime.fromisoformat(d["ts_prima"]) if d.get("ts_prima") else ts - dt.timedelta(seconds=60)
        voce |= {"mercato": mercato, "micro": delta, "prezzo": prezzo, "prezzo_dal_saldo": stimato,
                 "incerto": (ts - prima).total_seconds() > INCERTO_S}
        if not any(m["mercato"] == mercato for ms in modelli.values() for m in ms):
            out_fill.append(voce | {"esito": "senza modello"})
            continue
        if mercato in fine_per_mercato and ts > fine_per_mercato[mercato]:
            out_fill.append(voce | {"esito": "in attesa del modello"})
            continue
        cand = [e for e in eventi if e["usato"] is None and e["mercato"] == mercato and e["da"] <= ts and e["a"] >= prima]
        voce["candidati"] = [f"{e['slug']} #{e['n']} {e['evento']} {e['delta']:+g}" for e in cand]
        if not cand:
            out_fill.append(voce | {"esito": "non attribuito"})
            continue
        if len(cand) > MAX_EVENTI:
            out_fill.append(voce | {"esito": "da verificare", "motivo": f"{len(cand)} eventi del modello vicini"})
            continue
        giusti: list = []
        for k in range(1, len(cand) + 1):                 # il più piccolo insieme di eventi che fa la quantità
            giusti = [c for c in itertools.combinations(cand, k) if abs(sum(e["delta"] for e in c) - delta) < 1e-6]
            if giusti:
                break
        if len(giusti) != 1:
            out_fill.append(voce | {"esito": "da verificare", "motivo": "più modi di spiegarlo" if giusti
                                    else "gli eventi vicini non fanno questa quantità"})
            continue
        scelta = giusti[0]
        for e in scelta:
            e["usato"] = len(out_fill)
        voce["strategie"] = [{"slug": e["slug"], "n": e["n"], "evento": e["evento"], "micro": e["delta"]} for e in scelta]
        out_fill.append(voce | {"esito": "attribuito"})

    # ------------------------------------------------ gli eventi senza fill
    def buco(e) -> bool:
        """Fra l'ultima foto prima della barra e la prima dopo è passato troppo: la sentinella era ferma."""
        i, j = bisect.bisect_right(foto, e["da"]), bisect.bisect_left(foto, e["a"])
        if i == 0 or j == len(foto):
            return True
        return (foto[j] - foto[i - 1]).total_seconds() > BUCO_S + (e["a"] - e["da"]).total_seconds()

    liberi = [e for e in eventi if e["usato"] is None]
    for e in liberi:
        if e.get("stato"):
            continue
        opposti = [o for o in liberi if o is not e and not o.get("stato") and o["mercato"] == e["mercato"]
                   and o["da"] <= e["a"] and o["a"] >= e["da"] and abs(o["delta"] + e["delta"]) < 1e-6]
        if opposti:
            e["stato"] = opposti[0]["stato"] = "annullato"
        elif buco(e):
            e["stato"] = "non visto"
        else:
            e["stato"] = "mancato"

    # ------------------------------------------------ i trade del modello, con i fill reali
    per_evento = {(e["modello_id"], e["n"], e["evento"]): e for e in eventi}
    trade = []
    for slug, ms in modelli.items():
        for m in ms:
            for t in m["trade"]:
                ei, eu = per_evento.get((m["modello_id"], t["n"], "ingresso")), per_evento.get((m["modello_id"], t["n"], "uscita"))
                if ei is None and eu is None:
                    continue
                fi = out_fill[ei["usato"]] if ei and ei["usato"] is not None else None
                fu = out_fill[eu["usato"]] if eu and eu["usato"] is not None else None
                altro = eu if fi else ei
                if fi and fu:
                    stato = "eseguito"
                elif (fi or fu) and altro is not None and altro.get("stato") == "annullato":
                    stato = "netting"                     # l'altro lato si è annullato con un'altra strategia
                elif fi or fu:
                    stato = "solo ingresso" if fi else "solo uscita"
                else:
                    stato = (ei or eu).get("stato") or "mancato"
                punti_reali = None
                if fi and fu and fi.get("prezzo") is not None and fu.get("prezzo") is not None:
                    punti_reali = round((fu["prezzo"] - fi["prezzo"]) * t["lato"], 4)
                trade.append({"slug": slug, "giro_id": m["giro_id"], "n": t["n"], "lato": t["lato"],
                              "t_in": t["t_in"].isoformat(), "t_out": t["t_out"].isoformat(),
                              "punti_modello": float(t["punti"]), "stato": stato,
                              "fill_in": fi and {"ts": fi["ts"], "prezzo": fi.get("prezzo")},
                              "fill_out": fu and {"ts": fu["ts"], "prezzo": fu.get("prezzo")},
                              "punti_reali": punti_reali,
                              "scarto_punti": None if punti_reali is None else round(punti_reali - float(t["punti"]), 4)})
    trade.sort(key=lambda x: x["t_in"])
    conta = lambda xs, k: {s: sum(1 for x in xs if x[k] == s) for s in sorted({x[k] for x in xs})}
    return {"conto": cid, "dal": primo and primo.isoformat(), "al": ultimo and ultimo.isoformat(),
            "modelli": {s: [{"modello_id": m["modello_id"], "giro_id": m["giro_id"], "al": m["al"].isoformat(),
                             "mercato": m["mercato"]} for m in ms] for s, ms in modelli.items()},
            "senza_modello": senza, "fill": out_fill, "trade": trade,
            "riepilogo": {"fill": conta([f for f in out_fill if f["tipo"] == "fill"], "esito"), "trade": conta(trade, "stato")}}


# ---------------------------------------------------------------------------------------------------- dal saldo

def _chiave(simbolo: str) -> tuple[tuple[str, str | None], float]:
    """(mercato e mese, micro per contratto): MNQH27 e NQH27 sono lo stesso mercato, di taglia diversa."""
    r = radice(simbolo)
    return ((r[0], _mese(simbolo)), float(r[1])) if r else ((simbolo, None), 1.0)


def dal_saldo(conn: psycopg.Connection, cid: str) -> dict:
    """I numeri di un conto dalla sentinella, senza il modello e senza scrivere niente (13-19/12/2026: il riquadro
    del conto live leggeva solo i numeri scritti a mano nel conto, vuoti per un conto che nessuno aggiorna).

    - **P&L realizzato** = saldo chiuso di adesso meno saldo chiuso della prima foto. Il saldo chiuso è equity meno
      P&L aperto: le posizioni ancora aperte non ci sono (stanno a parte, `aperto_usd`). Non è netto o lordo per
      scelta nostra: è il saldo del conto, come lo scrive la piattaforma (le commissioni ci sono solo se il broker le
      scala dal saldo). I fill non portano le commissioni: `commissioni_usd` è sempre None.
    - **Trade** = giri del conto da piatto a piatto (o fino a un'inversione), dai fill senza doppioni. Il conto ha un
      solo netto per mercato: le uscite parziali non sono trade. Il P&L di un trade è la differenza fra i saldi
      chiusi alle sue uscite (corretti con `_righe_con_saldo`, quindi con il ritardo di MultiCharts). **Vinti**: trade con P&L > 0;
      None se il saldo di un'uscita non si può ricavare.
    - **Depositi e prelievi**: il saldo non li distingue dal P&L. Ogni salto del saldo chiuso fra due foto senza un
      fill nei SALDO_S secondi prima va in `variazioni_senza_fill`: è un deposito, un prelievo o un fill perso, e
      non si somma a niente. Il realizzato lo include comunque (la sentinella non ha altro): il riquadro lo avvisa.
    - Si parte dalla prima foto che la sentinella ha: il saldo prima non lo sa nessuno (97.796,5 il 14/12).
    """
    _versioni(conn, cid)                                          # NonTrovata se il conto non esiste
    prima = conn.execute("SELECT ts, dati FROM sentinella_riga WHERE conto = %s AND tipo = 'foto' "
                         "AND dati->>'equity' IS NOT NULL ORDER BY ts, seq NULLS FIRST, riga LIMIT 1", (cid,)).fetchone()
    if prima is None:
        return {"conto": cid, "foto": False}
    recenti = conn.execute("SELECT ts, dati FROM sentinella_riga WHERE conto = %s AND tipo = 'foto' "
                           "AND dati->>'equity' IS NOT NULL ORDER BY ts DESC, seq DESC NULLS LAST, riga DESC LIMIT 5",
                           (cid,)).fetchall()
    ultima = recenti[0]
    buona = next((x for x in recenti if saldo_aggiornato(x[1])), None)       # l'ultima foto con il saldo aggiornato
    saldo = lambda d: round(float(d["equity"]) - float(d.get("pnl_aperto") or 0), 2)
    saldo0 = saldo(prima[1])
    saldo1 = saldo(buona[1]) if buona else None
    righe = _righe_con_saldo(conn, cid)

    # i trade: da piatto a piatto
    pos: dict = {}
    trade: list[dict] = []
    ultimo = saldo0
    incompleto = False
    for tipo, ts, d, _ in righe:
        if tipo == "posizioni_iniziali":
            pos = {}
            for p in d.get("posizioni") or []:
                k, f = _chiave(str(p.get("simbolo") or ""))
                pos[k] = pos.get(k, 0.0) + float(p.get("qta") or 0) * f
            continue
        k, f = _chiave(d["simbolo"])
        qd = float(d["qta_dopo"]) * f
        netto_prima = sum(pos.values())
        pos[k] = qd
        netto = sum(pos.values())
        chiude = abs(netto_prima) > 1e-9 and (abs(netto) < 1e-9 or netto_prima * netto < 0)
        if not chiude:
            continue
        s = d.get("saldo_chiuso_dopo")
        if s is None:
            incompleto = True
            trade.append({"ts": ts.astimezone(UTC).isoformat(), "pnl_usd": None})
            continue
        trade.append({"ts": ts.astimezone(UTC).isoformat(), "pnl_usd": round(float(s) - ultimo, 2)})
        ultimo = float(s)
    noti = [t["pnl_usd"] for t in trade if t["pnl_usd"] is not None]

    # i salti del saldo chiuso senza un fill vicino
    salti = conn.execute(
        "WITH f AS (SELECT ts, (dati->>'equity')::float - coalesce((dati->>'pnl_aperto')::float, 0) s FROM sentinella_riga "
        "WHERE conto = %s AND tipo = 'foto' AND dati->>'equity' IS NOT NULL), "
        "g AS (SELECT ts, s, lag(s) OVER (ORDER BY ts) sp, lag(ts) OVER (ORDER BY ts) tp FROM f) "
        "SELECT tp, ts, s - sp FROM g WHERE abs(s - sp) > 0.005 ORDER BY ts", (cid,)).fetchall()
    ore_fill = [ts for tipo, ts, _, _ in righe if tipo == "fill"]
    senza_fill = [{"ts": t.astimezone(UTC).isoformat(), "importo_usd": round(x, 2)} for tp, t, x in salti
                  if not any(tp - dt.timedelta(seconds=SALDO_S) <= o <= t for o in ore_fill)]
    realizzato = None if saldo1 is None else round(saldo1 - saldo0, 2)
    return {"conto": cid, "foto": True, "dal": prima[0].astimezone(UTC).isoformat(), "al": ultima[0].astimezone(UTC).isoformat(),
            "saldo_inizio_usd": saldo0, "saldo_usd": saldo1, "equity_usd": float(ultima[1]["equity"]),
            "realizzato_usd": realizzato, "aperto_usd": float(ultima[1].get("pnl_aperto") or 0),
            "trade": len(trade), "vinti": None if incompleto else sum(1 for x in noti if x > 0),
            "pnl_trade_usd": None if incompleto else round(sum(noti), 2),
            "commissioni_usd": None, "variazioni_senza_fill": senza_fill}
