"""Il modello in avanti (fase 1 del piano del live): ogni strategia del book rifatta dal motore sui dati nuovi,
dal giorno in cui è entrata nel book. I suoi trade sono "il modello" contro cui le fasi 2 e 3 confrontano i conti.

- Le voci vengono dalla storia del book: un modello per (strategia, versione del python, ingresso nel book).
  L'ingresso è `attivo_dal` (o `deciso_il`) della prima versione del book che la contiene; se una versione
  successiva la toglie, il modello si ferma il giorno prima di quella versione. Il Lab non salva il book: lo legge.
  Dal 17/12/2026 ogni prop ha il suo book: il modello è uno per strategia (i trade in punti non dipendono dalla
  prop) e copre i periodi in cui la strategia sta in almeno un book; il dal vivo di ogni prop guarda i trade dal
  giorno in cui è entrata nel *suo* book, con i costi della *sua* prop.
- Un giro rifà tutto da `dal` (con il riscaldamento della strategia) all'ultimo giorno completo dei dati, nel
  processo separato delle run (run.in_processo, tipo "modello"), con i parametri di default del codice.
- Si rifà solo quando cambiano i dati della strategia (l'impronta del datalake) o il punto di arrivo: lo fa il
  thread del Lab ogni OGNI_S secondi, `python -m lab.modello` a mano.
- Il passato non cambia in silenzio: un trade chiuso nel giro prima che ora manca o ha uscita, quantità o punti
  diversi fa l'esito "cambiato", con la lista (confronta()); storia_cambiati() la rifà in lettura per il desk, anche
  dopo i giri "ok". Con i contratti continui aggiustati i prezzi si spostano a ogni rollover, i punti no: per questo
  il confronto è sui punti.
- `replica` dice se il python ha una replica di MultiCharts registrata nel Lab (lab/python_storico.py): con il
  codice, o dopo sul python che c'era già (registra_replica). Senza, il modello lo dice invece di darlo per
  verificato.
- **La panchina** (14/12/2026, migrazione 022): ogni altra strategia con il Python nel motore, uccise comprese, ha
  un modello di tipo "panchina", solo per vedere che fa. Parte dal giorno dopo la sua entrata in panchina (solo
  giorni nuovi, come i genomi del Paperlab: per le strategie mai arrivate all'OOS, partire prima sarebbe fare il loro
  OOS fuori dal protocollo), o dall'uscita dal book; se entra nel book si ferma il giorno prima. Non decide niente:
  il dal vivo e i trade reali dei conti leggono solo i modelli del book, e una strategia che va bene in panchina
  riparte da s1 come idea nuova. I giri della panchina vengono dopo quelli del book, e un errore non li ferma.

Tabelle: lab/migrazioni/017_modello.sql.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import threading
from zoneinfo import ZoneInfo

import psycopg

import dati as barre
from lab import freschezza, impostazioni, run, strategie
from lab.strategie import NonTrovata

log = logging.getLogger("lab.modello")
OGNI_S = 600.0
BLOCCO = 0x6D6F64656C6C6F                       # pg_advisory_lock: un giro alla volta, anche con più processi
_ULTIMO: dict = {}                                # l'ultimo giro del thread
_VISTI: dict[int, tuple] = {}                     # modello -> (impronta, fino) dell'ultimo controllo: un giro non si
                                                  # rifà finché i dati non cambiano, anche se non ha scritto niente


def voci_per_prop(conn: psycopg.Connection) -> dict[str, list[dict]]:
    """{prop: [{slug, dal, fino}]} dalla storia del book di ogni prop, in ordine di versione. fino: la data della
    versione che l'ha tolta (si ferma il giorno prima), None se è nel book in vigore di quella prop."""
    out = {}
    for prop in impostazioni.chiavi(conn, "book"):
        aperte: dict[str, str] = {}
        voci_prop = []
        for r in impostazioni.storia(conn, "book", prop):
            corpo = impostazioni.versione(conn, "book", r["versione"], chiave=prop)["corpo"]
            d = str(corpo.get("attivo_dal") or corpo["deciso_il"])
            dentro = [v["slug"] for v in corpo["strategie"]]
            for s in list(aperte):
                if s not in dentro:
                    voci_prop.append({"slug": s, "dal": aperte.pop(s), "fino": d})
            for s in dentro:
                aperte.setdefault(s, d)
        out[prop] = voci_prop + [{"slug": s, "dal": d, "fino": None} for s, d in aperte.items()]
    return out


def voci(conn: psycopg.Connection) -> list[dict]:
    """[{slug, dal, fino}] di tutti i book: il modello di una strategia è uno solo, qualunque sia la prop (i trade in
    punti sono gli stessi), e copre i periodi in cui sta in almeno un book. Due periodi che si toccano o si
    sovrappongono (una strategia in due book) fanno un modello solo, dal primo giorno. Con un book solo è la storia
    di quel book."""
    per_slug: dict[str, list[tuple[str, str | None]]] = {}
    for vs in voci_per_prop(conn).values():
        for v in vs:
            per_slug.setdefault(v["slug"], []).append((v["dal"], v["fino"]))
    out = []
    for slug, periodi in per_slug.items():
        periodi.sort()
        dal, fino = periodi[0]
        for d, f in periodi[1:]:
            if fino is None or d <= fino:                      # si toccano o si sovrappongono: un periodo solo
                fino = None if (fino is None or f is None) else max(fino, f)
            else:
                out.append({"slug": slug, "dal": dal, "fino": fino})
                dal, fino = d, f
        out.append({"slug": slug, "dal": dal, "fino": fino})
    return sorted(out, key=lambda v: (v["fino"] is None, v["fino"] or "", v["dal"], v["slug"]))


def _domani() -> dt.date:
    """Il giorno dopo, a Chicago: una strategia che entra oggi in panchina conta dal giorno di sessione dopo."""
    return dt.datetime.now(ZoneInfo("America/Chicago")).date() + dt.timedelta(days=1)


def voci_panchina(conn: psycopg.Connection, book: list[dict] | None = None) -> list[dict]:
    """[{slug, dal, fino, tipo: "panchina"}]: le strategie con il python fuori dal book in vigore. dal: quello del suo
    modello di panchina se c'è (e da allora non è stata nel book), se no domani o l'uscita dal book, se dopo. Chi è
    nel book e aveva una panchina prima: la panchina si ferma il giorno dell'ingresso."""
    book = voci(conn) if book is None else book
    out = []
    for (slug,) in conn.execute("SELECT slug FROM strategia ORDER BY slug").fetchall():
        try:
            strategie.codice(conn, slug, "python")
        except NonTrovata:
            continue
        sue = [v for v in book if v["slug"] == slug]
        r = conn.execute("SELECT max(dal) FROM modello WHERE slug = %s AND tipo = 'panchina'", (slug,)).fetchone()
        p = r[0].isoformat() if r and r[0] else None
        ora = next((v for v in sue if v["fino"] is None), None)
        if ora is not None:                                   # nel book: la panchina di prima si ferma
            if p and p < ora["dal"]:
                out.append({"slug": slug, "dal": p, "fino": ora["dal"], "tipo": "panchina"})
            continue
        if p is None or any(v["dal"] >= p for v in sue):      # nuova, o è stata nel book dopo l'ultima panchina
            p = max([_domani().isoformat()] + [v["fino"] for v in sue])
        out.append({"slug": slug, "dal": p, "fino": None, "tipo": "panchina"})
    return out


def replica(conn: psycopg.Connection, slug: str, versione: int) -> dict:
    """L'ultima replica registrata per quella versione del python: con il codice, o dopo ("replica_python")."""
    for e in reversed(strategie.eventi(conn, slug)):
        di_codice = e.get("kind") == "codice" and e.get("linguaggio") == "python"
        if (di_codice or e.get("kind") == "replica_python") and e.get("versione") == versione and e.get("replica"):
            return {"registrata": True, "report": [
                {k: x.get(k) for k in ("nome_file", "fase", "quota", "scarto", "ok")} for x in e["replica"]]}
    return {"registrata": False,
            "nota": "nessuna replica di MultiCharts registrata nel Lab per questo python (entrato con lo storico)"}


def stato_replica(r: dict) -> str:
    """"ok" | "non registrata" | "non superata" (registrata, ma almeno un report non torna)."""
    if not r.get("registrata"):
        return "non registrata"
    report = r.get("report") or []
    return "ok" if report and all(x.get("ok") is True for x in report) else "non superata"


def _modello(conn: psycopg.Connection, slug: str, k: dict, dal: str, tipo: str = "book") -> int:
    r = conn.execute("SELECT id FROM modello WHERE slug = %s AND codice_versione = %s AND dal = %s AND tipo = %s",
                     (slug, k["versione"], dal, tipo)).fetchone()
    if r:
        return r[0]
    return conn.execute(
        "INSERT INTO modello (slug, codice_versione, dal, motore, replica, tipo) VALUES (%s,%s,%s,%s,%s,%s) RETURNING id",
        (slug, k["versione"], dal, json.dumps(k["motore"]), json.dumps(replica(conn, slug, k["versione"])), tipo)
    ).fetchone()[0]


def _ultimo_giro(conn: psycopg.Connection, mid: int, solo_buoni: bool = False) -> dict | None:
    r = conn.execute("SELECT id, fino, al, impronta, esito, errore, aperti FROM modello_giro WHERE modello_id = %s"
                     + (" AND esito <> 'errore'" if solo_buoni else "") + " ORDER BY id DESC LIMIT 1",
                     (mid,)).fetchone()
    return None if r is None else {"id": r[0], "fino": r[1] and r[1].isoformat(), "al": r[2] and r[2].isoformat(),
                                    "impronta": r[3], "esito": r[4], "errore": r[5], "aperti": r[6]}


def _firma(impronta) -> list:
    return sorted((x.get("nome"), x.get("sha256")) for x in (impronta or []))


def _punti(t: dict) -> float:
    return (t["p_out"] - t["p_in"]) * t["lato"] * t["qta"]


def trade(conn: psycopg.Connection, giro_id: int) -> list[dict]:
    return [{"t_in": a.isoformat(), "lato": b, "qta": c, "p_in": float(d), "t_out": e.isoformat(), "p_out": float(f),
             "nome_out": g, "punti": float(h)}
            for a, b, c, d, e, f, g, h in conn.execute(
                "SELECT t_in, lato, qta, p_in, t_out, p_out, nome_out, punti FROM modello_trade WHERE giro_id = %s "
                "ORDER BY n", (giro_id,))]


def _sig(tr: list[dict]) -> list[tuple]:
    return [(t["t_in"][:16], t["lato"], t["qta"], (t["t_out"] or "")[:16], round(_punti(t), 6)) for t in tr]


def taglio(al: str, ore: int = 0) -> str:
    """Dove finiscono i dati di un giro fino ad `al`, nell'orologio della strategia: la mezzanotte di Chicago dopo
    `al`, spostata di `ore` (oro: New York, l'1:00)."""
    fine = dt.datetime.combine(dt.date.fromisoformat(al) + dt.timedelta(days=1), dt.time(0, 0))
    return (fine + dt.timedelta(hours=ore)).isoformat()[:16]


def _lato(t: dict | None) -> dict | None:
    return None if t is None else {"t_out": t["t_out"], "p_out": t["p_out"], "qta": t["qta"],
                                   "punti": round(_punti(t), 6)}


def confronta(prima: list[dict], ora: list[dict], al_prima: str, ore: int = 0, aperti_prima: list[dict] = (),
              aperti_ora: list[dict] = (), al_ora: str | None = None) -> list[dict]:
    """I trade chiusi di un giro che il giro dopo non conferma. Chiave: ora d'ingresso e lato. Una voce per trade:
    tipo "uscita" (chiuso in tutti e due, con uscita, quantità o punti diversi), "riaperto" (ora è ancora aperto),
    "sparito", "nuovo" (chiuso dentro i dati del giro di prima e allora assente); prima, dopo; vecchio_difetto.

    Il confronto si fa sulla finestra che i due giri hanno in comune (`al` più basso: chi esce dal book si accorcia),
    con il taglio nell'orologio della strategia (taglio()). Chi c'era si cerca fra tutti i chiusi e gli aperti di ora:
    un'uscita spostata oltre la finestra è un'uscita cambiata, non un trade sparito.

    vecchio_difetto: fino al 28/12/2026 una posizione notturna ancora aperta all'ultima barra caricata risultava chiusa
    "EOD". Si riconosce da lì (EOD sul taglio, poi ancora aperta o uscita più tardi): non è il passato che cambia.

    Non è un cambiamento nemmeno la barra tagliata a metà: un'uscita sul taglio che resta a quell'ora con un altro
    prezzo (il minuto della mezzanotte appartiene al giorno dopo, e il giro di prima non lo aveva)."""
    chiave = lambda t: (t["t_in"][:16], t["lato"])
    firma = lambda t: (t["t_out"][:16], t["qta"], round(_punti(t), 6))
    fine = taglio(min(al_prima, al_ora or al_prima), ore)
    ultima = (dt.datetime.fromisoformat(fine) - barre.PAUSA).isoformat()[:16]
    accorciato = al_ora is not None and al_ora < al_prima
    tutti_prima = {chiave(t) for t in prima}
    a = {chiave(t): t for t in prima if not (accorciato and t["t_out"][:16] >= fine)}
    b = {chiave(t): t for t in ora}
    aperti = {chiave(t) for t in aperti_ora}
    erano_aperti = {chiave(t) for t in aperti_prima}
    out = []
    for k in sorted(set(a) | set(b)):
        x, y = a.get(k), b.get(k)
        if x is None:
            if k in tutti_prima or k in erano_aperti or y["t_out"][:16] >= fine:
                continue
            tipo = "nuovo"
        elif y is None:
            tipo = "riaperto" if k in aperti else "sparito"
        elif firma(x) == firma(y) or (x["t_out"][:16] >= fine and y["t_out"][:16] == x["t_out"][:16]
                                      and x["qta"] == y["qta"]):
            continue
        else:
            tipo = "uscita"
        difetto = (x is not None and x.get("nome_out") == "EOD" and x["t_out"][:16] >= ultima
                   and (tipo == "riaperto" or (tipo == "uscita" and y["t_out"][:16] > x["t_out"][:16])))
        out.append({"t_in": (x or y)["t_in"], "lato": k[1], "tipo": tipo, "prima": _lato(x), "dopo": _lato(y),
                    "vecchio_difetto": difetto})
    return out


def _testo(d: dict) -> str:
    """Una voce di confronta() in una riga, per modello_giro.cambiati."""
    testa = f"{d['t_in'][:16]} lato {d['lato']:+d}: "
    a, b = d["prima"], d["dopo"]
    if d["tipo"] == "sparito":
        out = "c'era, ora non c'è"
    elif d["tipo"] == "nuovo":
        out = "non c'era, ora c'è"
    elif d["tipo"] == "riaperto":
        out = f"era chiuso (uscita {a['t_out'][:16]}, punti {a['punti']:+.2f}), ora è ancora aperto"
    else:
        out = (f"uscita {a['t_out'][:16]} → {b['t_out'][:16]}, prezzo {a['p_out']:.2f} → {b['p_out']:.2f}, "
               f"punti {a['punti']:+.2f} → {b['punti']:+.2f}")
    if d["vecchio_difetto"]:
        out += " (chiusura provvisoria del vecchio calcolo: non è un cambiamento)"
    return testa + out


def storia_cambiati(conn: psycopg.Connection, mid: int, ore: int = 0) -> list[dict]:
    """Tutti i trade chiusi che un giro del modello ha cambiato, dal più recente, anche se i giri dopo sono "ok". Si
    ricalcola dai trade salvati (ogni giro segnato contro il giro buono prima di lui): vale anche per i giri già
    scritti, che non si toccano. A ogni voce di confronta() si aggiungono giro_id e il (quando è stato visto)."""
    giri = conn.execute("SELECT id, al, aperti, creato_il, cambiati <> '[]'::jsonb FROM modello_giro "
                        "WHERE modello_id = %s AND esito <> 'errore' ORDER BY id", (mid,)).fetchall()
    out = []
    for prec, (gid, al, aperti, il, segnato) in zip(giri, giri[1:]):
        if not segnato or prec[1] is None or al is None:
            continue
        diff = confronta(trade(conn, prec[0]), trade(conn, gid), prec[1].isoformat(), ore, prec[2], aperti,
                         al.isoformat())
        out += [d | {"giro_id": gid, "il": il.isoformat()} for d in diff]
    return out[::-1]


def gira(conn: psycopg.Connection, voce: dict, forza: bool = False, dati: dict | None = None) -> dict:
    """Un giro di una voce. Ritorna {slug, tipo, giro_id|None, esito, motivo}. dati: l'impronta dei dati per simbolo,
    letta una volta per giro di tutte le voci."""
    r = _gira(conn, voce, forza, {} if dati is None else dati)
    return {"slug": voce["slug"], "tipo": voce.get("tipo", "book"), **r}


def _gira(conn: psycopg.Connection, voce: dict, forza: bool, dati: dict) -> dict:
    slug = voce["slug"]
    try:
        k = strategie.codice(conn, slug, "python")
    except NonTrovata:
        return {"giro_id": None, "esito": "saltato", "motivo": "nessun python nel motore"}
    mid = _modello(conn, slug, k, voce["dal"], voce.get("tipo", "book"))
    sim = k["motore"]["simbolo"]
    fino = voce["fino"]
    al_max = (dt.date.fromisoformat(fino) - dt.timedelta(days=1)).isoformat() if fino else None
    prec = _ultimo_giro(conn, mid)
    if not forza and prec is not None and fino and prec["fino"] == fino and prec["al"] == al_max:
        return {"giro_id": prec["id"], "esito": "uguale", "motivo": "uscita dal book: modello chiuso"}
    if not forza and prec is not None:
        from lab import dati_lake
        chiave = (sim, tuple(k["motore"].get("extra", ())))
        if chiave not in dati:
            try:
                dati[chiave] = dati_lake.prepara(sim, k["motore"].get("extra", ()))
            except dati_lake.ErroreDati as e:
                dati[chiave] = e
        ora = dati[chiave]
        if isinstance(ora, Exception):
            return {"giro_id": None, "esito": "saltato", "motivo": f"dati: {ora}"}
        if _VISTI.get(mid) == (_firma(ora), fino) or (prec["fino"] == fino and _firma(prec["impronta"]) == _firma(ora)):
            return {"giro_id": prec["id"], "esito": "uguale", "motivo": "dati e book come prima"}

    req = {"tipo": "modello", "codice": k["testo"], "motore": k["motore"], "parametri": {}, "nome": slug,
           "dal": voce["dal"], "al": al_max, "s1_giorni": None, "memoria_max": run.MEMORIA_MAX}
    ris, impronta, _ = run.in_processo(req, sim, f"modello_{slug}_")
    commit = run._commit_motore()
    visto = (_firma(impronta), fino)
    with conn.transaction():
        if not ris.get("ok"):
            if not forza and prec and prec["esito"] == "errore" and prec["fino"] == fino \
                    and prec["errore"] == str(ris.get("errore"))[:4000]:
                _VISTI[mid] = visto                    # lo stesso errore sui dati nuovi: non si riscrive
                return {"giro_id": prec["id"], "esito": "errore", "motivo": ris.get("errore")}
            (gid,) = conn.execute(
                "INSERT INTO modello_giro (modello_id, fino, impronta, commit_motore, esito, errore) "
                "VALUES (%s,%s,%s,%s,'errore',%s) RETURNING id",
                (mid, fino, json.dumps(impronta), commit, str(ris.get("errore"))[:4000])).fetchone()
            _VISTI[mid] = visto
            return {"giro_id": gid, "esito": "errore", "motivo": ris.get("errore")}
        chiusi = [t for t in ris["trade"] if t["t_out"]]
        buono = _ultimo_giro(conn, mid, solo_buoni=True)
        prima = trade(conn, buono["id"]) if buono else []
        aperti = ris.get("aperti", [])
        diff = confronta(prima, chiusi, buono["al"], k["motore"].get("ore", 0), buono["aperti"], aperti,
                         ris["al"]) if buono and buono["al"] else []
        veri = [d for d in diff if not d["vecchio_difetto"]]
        if buono and not diff and buono["al"] == ris["al"] and buono["fino"] == fino and prec["esito"] != "errore" \
                and _sig(prima) == _sig(chiusi) and _sig(buono["aperti"]) == _sig(aperti):
            _VISTI[mid] = visto                        # dati nuovi (il recente di oggi), stessi trade: niente giro
            return {"giro_id": buono["id"], "esito": "uguale", "motivo": "dati nuovi, stessi trade"}
        (gid,) = conn.execute(
            "INSERT INTO modello_giro (modello_id, fino, al, impronta, commit_motore, esito, trade, punti, aperti, "
            "cambiati) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
            (mid, fino, ris["al"], json.dumps(impronta), commit, "cambiato" if veri else "ok", len(chiusi),
             round(sum(_punti(t) for t in chiusi), 6), json.dumps(aperti), json.dumps([_testo(d) for d in diff]))
        ).fetchone()
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO modello_trade (giro_id, n, lato, qta, t_in, p_in, t_out, p_out, nome_out, punti) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                [(gid, i + 1, t["lato"], t["qta"], t["t_in"], t["p_in"], t["t_out"], t["p_out"], t.get("nome_out"),
                  _punti(t)) for i, t in enumerate(chiusi)])
    _VISTI[mid] = visto
    if veri:
        log.warning("modello %s: %d trade del passato cambiati", slug, len(veri))
    return {"giro_id": gid, "esito": "cambiato" if veri else "ok", "motivo": None}


def aggiorna(conn: psycopg.Connection, forza: bool = False) -> list[dict]:
    """Tutte le voci del book, poi quelle della panchina. Un giro alla volta (advisory lock): se un altro processo
    sta girando, niente. Un errore di una voce della panchina non ferma le altre."""
    (preso,) = conn.execute("SELECT pg_try_advisory_lock(%s)", (BLOCCO,)).fetchone()
    if not preso:
        return [{"slug": None, "giro_id": None, "esito": "saltato", "motivo": "un altro giro è in corso"}]
    try:
        dati: dict = {}
        book = voci(conn)
        out = [gira(conn, v, forza, dati) for v in book]
        for v in voci_panchina(conn, book):
            try:
                out.append(gira(conn, v, forza, dati))
            except Exception as e:                       # noqa: BLE001 - la panchina non ferma il book né le altre
                log.warning("modello di panchina %s: %s", v["slug"], e)
                out.append({"slug": v["slug"], "tipo": "panchina", "giro_id": None, "esito": "errore",
                            "motivo": f"{type(e).__name__}: {e}"})
        return out
    finally:
        conn.execute("SELECT pg_advisory_unlock(%s)", (BLOCCO,))


def elenco(conn: psycopg.Connection) -> list[dict]:
    """Per l'API: ogni modello con il suo ultimo giro (e l'ultimo buono, se l'ultimo è un errore)."""
    out = []
    for mid, slug, ver, dal, creato, tipo in conn.execute(
            "SELECT id, slug, codice_versione, dal, creato_il, tipo FROM modello ORDER BY slug, id").fetchall():
        ult = conn.execute(
            "SELECT id, fino, al, esito, errore, trade, punti, aperti, cambiati, commit_motore, creato_il "
            "FROM modello_giro WHERE modello_id = %s ORDER BY id DESC LIMIT 1", (mid,)).fetchone()
        g = None if ult is None else {
            "id": ult[0], "fino": ult[1] and ult[1].isoformat(), "al": ult[2] and ult[2].isoformat(),
            "esito": ult[3], "errore": ult[4], "trade": ult[5], "punti": float(ult[6]), "aperti": ult[7],
            "cambiati": ult[8], "commit_motore": ult[9], "il": ult[10].isoformat()}
        buono = _ultimo_giro(conn, mid, solo_buoni=True)
        out.append({"id": mid, "slug": slug, "tipo": tipo, "codice_versione": ver, "dal": dal.isoformat(),
                    "replica": replica(conn, slug, ver),      # di oggi: la colonna è quella di quando è nato
                    "creato_il": creato.isoformat(), "ultimo_giro": g, "ultimo_buono": buono and buono["id"]})
    return out


def _costi_panchina(conn: psycopg.Connection, motore: dict, punto: float,
                    tr: list[dict]) -> tuple[list[float], float | None, str | None]:
    """(il costo di ogni trade per 1 micro, quello da mostrare, avviso). I futures del Paperlab: commissioni_base più
    lo slippage del perimetro. Con comm_pct nel motore (perpetual): la % sui due prezzi di ogni trade più lo slippage.
    Altrimenti il costo non si conosce: i numeri restano lordi e lo si dice."""
    from lab import paperlab, simulatore, slippage
    mercato, pct = motore["simbolo"], float(motore.get("comm_pct") or 0)
    if pct:
        _, tick_di = simulatore.tick_perimetro(conn)
        fisso = 2 * (float(motore.get("comm_lato") or 0) + (tick_di(mercato) or 0) * float(motore.get("tick") or 0)
                     * punto) / 10
        costi = [fisso + slippage.commissione_percentuale(pct, t, punto) / 10 for t in tr]
        return costi, round(sum(costi) / len(costi), 4) if costi else None, None
    if mercato in paperlab.MERCATI:
        c = paperlab.costo_micro(conn, mercato)
        return [c] * len(tr), c, None
    return [0.0] * len(tr), None, f"{mercato}: costo non riconosciuto, i numeri sono al lordo di commissioni e slippage"


def panchina(conn: psycopg.Connection, tipi: tuple[str, ...] = ("panchina",)) -> list[dict]:
    """Per il desk: ogni strategia in panchina (con tipi=("book", "panchina") anche quelle del book) con l'ultimo
    giro buono del suo modello più nuovo e i numeri per 1 micro, al netto della commissione del micro (commissioni_base)
    e dello slippage del perimetro (come il Paperlab; perpetual: la commissione in percentuale, _costi_panchina); `props`: le prop che la hanno nel book in vigore. catena dice se è un'idea (registro) o una strategia dello storico."""
    from lab import paperlab
    out = []
    nei_book = {}                                  # slug -> le prop che lo hanno nel book in vigore
    for prop, vs in voci_per_prop(conn).items():
        for v in vs:
            if v["fino"] is None:
                nei_book.setdefault(v["slug"], []).append(prop)
    for mid, slug, dal, motore, titolo, tipo, cat, ver in conn.execute(
            "SELECT DISTINCT ON (m.slug, m.tipo) m.id, m.slug, m.dal, m.motore, s.titolo, m.tipo, s.catena, "
            "m.codice_versione "
            "FROM modello m JOIN strategia s ON s.slug = m.slug WHERE m.tipo = ANY(%s) "
            "ORDER BY m.slug, m.tipo, m.dal DESC, m.codice_versione DESC, m.id DESC", (list(tipi),)).fetchall():
        ult = _ultimo_giro(conn, mid)
        buono = ult if ult and ult["esito"] != "errore" else _ultimo_giro(conn, mid, solo_buoni=True)
        mercato, punto = motore["simbolo"], float(motore.get("punto") or 0)
        tr = trade(conn, buono["id"]) if buono else []
        costi, costo, ignoto = _costi_panchina(conn, motore, punto, tr)
        dollari = [(t["t_out"], _punti(t) / (t["qta"] or 1) * punto / 10 - c) for t, c in zip(tr, costi)]
        m = paperlab.metriche(dollari, buono and buono["al"])
        m.pop("llr", None)                    # niente test sequenziale: la panchina non promuove
        out.append({"modello_id": mid, "slug": slug, "titolo": titolo, "tipo": tipo, "catena": cat,
                    "mercato": mercato, "dal": dal.isoformat(),
                    "al": buono and buono["al"], "fino": (ult or {}).get("fino"), "esito": ult and ult["esito"],
                    "errore": ignoto or (ult and ult["errore"]), "aperti": len((buono or {}).get("aperti") or []),
                    "props": nei_book.get(slug, []) if tipo == "book" else [],
                    "costo_micro": costo, "ultimo_trade": tr[-1]["t_out"] if tr else None,
                    "replica": stato_replica(replica(conn, slug, ver)),
                    "cambiati": storia_cambiati(conn, mid, motore.get("ore", 0)),
                    "vecchio": freschezza.vecchi(mercato, buono and buono["al"], fino=(ult or {}).get("fino")), **m})
    return out


def ciclo(pool, ferma: threading.Event, ogni_s: float = OGNI_S) -> None:
    """Il thread del Lab: ogni OGNI_S secondi controlla se i dati delle strategie del book sono cambiati."""
    while not ferma.is_set():
        ora = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
        try:
            with pool.connection() as c:
                esito = aggiorna(c)
                from lab import dal_vivo               # la fase 3: gli stati sui giri nuovi (o perimetro e book nuovi)
                _ULTIMO.update(ts=ora, esito=esito, stati=dal_vivo.aggiorna(c), errore=None)
        except Exception as e:                       # un errore non ferma il Lab: si riprova al giro dopo
            log.warning("modello: %s", e)
            _ULTIMO.update(ts=ora, errore=f"{type(e).__name__}: {e}")
        ferma.wait(ogni_s)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="lab.modello", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--forza", action="store_true", help="rifà i giri anche se dati e book non sono cambiati")
    a = ap.parse_args(argv)
    from lab import db
    with db.connetti() as c:
        for r in aggiorna(c, a.forza):
            print(json.dumps(r, ensure_ascii=False))


if __name__ == "__main__":
    main()
