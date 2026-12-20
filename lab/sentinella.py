"""Il Lab e la sentinella dei conti (live-sentinel). Il Lab comanda e la sentinella esegue; dal 05/12/2026 i dati
viaggiano dal bridge su Railway (live-sentinel/bridge, PIANO-LIVE fase 0a), non più da cartelle Syncthing:
- il Lab carica `regole.json` sul bridge (quali conti guardare, con quali regole della prop), solo quando cambia;
  la sentinella sul VPS lo legge da lì;
- il Lab prende dal bridge le righe del diario che la sentinella ha mandato (foto dei conti, avvisi, battiti), dopo
  l'ultima che ha (`seq`): una riga del diario, una riga di `sentinella_riga`, con la stessa chiave (file, riga);
- i conti mostrano il dato dal vivo: l'ultima foto, la distanza dal MLL, gli avvisi;
- `bridge_stato` dice al desk se il VPS parla (l'ultima riga arrivata sul bridge), se le barre di MultiCharts
  arrivano a mercato aperto e se il Lab prende il diario.

Nel container il thread `ciclo` lo fa ogni 15 secondi se LAB_BRIDGE_URL e LAB_BRIDGE_TOKEN (il token del Mac) sono
impostate. A mano:
    python -m lab.sentinella
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import os
import threading
import urllib.error
import urllib.request
from zoneinfo import ZoneInfo

import psycopg

from lab import db, impostazioni

log = logging.getLogger("lab.sentinella")
REGOLE = ("conto", "target", "mll", "trailing", "lock_sopra_conto", "dll", "dll_tipo", "max_micro")
GUARDATI = ("aperto", "funded")
# gli avvisi della sentinella: quota del margine (MLL o DLL) rimasta per "attenzione" e "pericolo", e dopo quanti
# secondi senza dati a mercato aperto un conto è "fermo". Le decide il Lab: viaggiano in regole.json.
AVVISI = {"soglie": [0.5, 0.25], "soglia_fermo_s": 120}


def regole(conn: psycopg.Connection) -> dict:
    """Le regole per la sentinella: i conti aperti (eval o funded) con il numero del conto. Le eval con le regole
    della prop alla versione di prop_eval dell'apertura; funded e live senza regole di prop (solo i dati e il file
    fermo), finché il Lab non ha le regole dei funded per conto."""
    out = []
    for cid, dest, corpo in conn.execute(
            "SELECT c.id, c.destinazione, v.corpo FROM conto c JOIN LATERAL (SELECT corpo FROM conto_versione "
            "WHERE conto = c.id ORDER BY n DESC LIMIT 1) v ON true ORDER BY c.id"):
        if corpo["esito"] not in GUARDATI or not (corpo.get("account_id") or "").strip():
            continue
        voce = {"conto": cid, "account": corpo["account_id"].strip(), "destinazione": dest,
                "nome": corpo.get("prop") or corpo.get("broker") or cid}
        if dest == "prop" and corpo["esito"] == "aperto" and corpo.get("prop"):
            pe = (impostazioni.versione(conn, "prop_eval", corpo["prop_eval_versione"]) if corpo.get("prop_eval_versione")
                  else impostazioni.ultima(conn, "prop_eval"))
            p = (pe or {}).get("corpo", {}).get("programmi", {}).get(corpo["prop"])
            if p:
                voce |= {"nome": p["nome"], "conto_usd": p["conto"], **{k: p.get(k) for k in REGOLE if k != "conto"},
                         "picco": corpo.get("picco_usd") or p["conto"]}
        out.append(voce)
    return {"v": 1, "da": "lab", "avvisi": AVVISI, "conti": out}


def stato(conn: psycopg.Connection, avvisi: int = 20) -> dict:
    """L'ultimo battito, gli avvisi recenti e l'ultima foto di ogni conto."""
    b = conn.execute("SELECT ts, dati FROM sentinella_riga WHERE tipo = 'battito' ORDER BY ts DESC LIMIT 1").fetchone()
    av = conn.execute("SELECT ts, dati FROM sentinella_riga WHERE tipo = 'avviso' ORDER BY ts DESC LIMIT %s",
                      (avvisi,)).fetchall()
    return {"configurata": configurata(),
            "battito": {"ts": b[0].isoformat(), **b[1]} if b else None,
            "avvisi": [{"ts": t.isoformat(), **d} for t, d in av], "dal_vivo": dal_vivo(conn)}


def dal_vivo(conn: psycopg.Connection, conto: str | None = None) -> dict[str, dict]:
    """Per conto: l'ultima foto (equity, limite, distanza, posizioni) e quanti avvisi nelle ultime 24 ore."""
    sql = ("SELECT DISTINCT ON (conto) conto, ts, dati FROM sentinella_riga WHERE tipo = 'foto' AND conto IS NOT NULL"
           + (" AND conto = %s" if conto else "") + " ORDER BY conto, ts DESC")
    out = {c: {"ts": t.isoformat(), **{k: d.get(k) for k in ("equity", "pnl_aperto", "limite", "distanza", "picco", "mll",
                                                              "inizio_giorno", "posizioni")}}
           for c, t, d in conn.execute(sql, (conto,) if conto else ())}
    for c, n in conn.execute("SELECT conto, count(*) FROM sentinella_riga WHERE tipo = 'avviso' AND conto IS NOT NULL "
                             "AND ts > now() - interval '24 hours' GROUP BY conto"):
        if c in out:
            out[c]["avvisi_24h"] = n
    return out


def storia(conn: psycopg.Connection, conto: str, limite: int = 2000) -> dict:
    foto = conn.execute("SELECT ts, dati FROM sentinella_riga WHERE conto = %s AND tipo = 'foto' ORDER BY ts DESC "
                        "LIMIT %s", (conto, limite)).fetchall()
    av = conn.execute("SELECT ts, dati FROM sentinella_riga WHERE conto = %s AND tipo = 'avviso' ORDER BY ts DESC "
                      "LIMIT 200", (conto,)).fetchall()
    return {"foto": [{"ts": t.isoformat(), "equity": d.get("equity"), "limite": d.get("limite"),
                      "distanza": d.get("distanza")} for t, d in reversed(foto)],
            "avvisi": [{"ts": t.isoformat(), **d} for t, d in av]}


PERIODI = {"giorno": dt.timedelta(days=1), "settimana": dt.timedelta(days=7), "tutto": None}
BUCO_S = 300            # le foto arrivano ogni minuto, sempre (anche a mercato chiuso): 5 minuti senza foto è un buco
PUNTI_SERIE = 300       # gli intervalli in cui si divide il periodo: la serie ha al massimo 6 punti per intervallo


def _scelti(righe: list[dict]) -> list[dict]:
    """Di un intervallo tiene le foto vere che contano: la prima, l'ultima, i massimi e i minimi di equity e di saldo
    chiuso (equity meno pnl_aperto). Mai punti inventati; in ordine di tempo."""
    if len(righe) <= 2:
        return righe
    i = {0, len(righe) - 1}
    for chiave in ("equity", "saldo"):
        v = [r[chiave] for r in righe]
        i |= {v.index(min(v)), v.index(max(v))}
    return [righe[k] for k in sorted(i)]


def serie(conn: psycopg.Connection, conto: str, periodo: str = "tutto", adesso: dt.datetime | None = None,
          punti: int = PUNTI_SERIE) -> dict:
    """La serie dell'equity del conto per il grafico, su tutto il periodo e ridotta nel server: il periodo si divide
    in `punti` intervalli e di ognuno restano la prima e l'ultima foto, il massimo e il minimo di equity e del saldo
    chiuso (sono foto vere, con i loro numeri). Un buco (più di BUCO_S senza foto) chiude l'intervallo e il punto
    dopo il buco ha `buco: true`, così la linea non lo unisce al precedente. Niente prima della prima foto.
    `dal` è la prima foto del conto (sempre, anche per giorno e settimana); `ultima` l'ultima nel periodo."""
    if periodo not in PERIODI:
        raise ValueError(f"periodo sconosciuto: {periodo} (giorno, settimana, tutto)")
    adesso = adesso or dt.datetime.now(dt.timezone.utc)
    durata = PERIODI[periodo]
    da = adesso - durata if durata else None
    prima, totali = conn.execute("SELECT min(ts), count(*) FROM sentinella_riga WHERE conto = %s AND tipo = 'foto'",
                                 (conto,)).fetchone()
    vuota = {"periodo": periodo, "dal": prima.isoformat() if prima else None, "foto_totali": totali, "foto": 0,
             "ultima": None, "con_limite": False, "intervallo_s": None, "punti": []}
    if not totali:
        return vuota
    righe = [{"ts": t, "equity": float(e), "aperto": float(a or 0), "saldo": float(e) - float(a or 0),
              "limite": float(li) if li is not None else None}
             for t, e, a, li in conn.execute(
                 "SELECT ts, dati->>'equity', dati->>'pnl_aperto', dati->>'limite' FROM sentinella_riga "
                 "WHERE conto = %s AND tipo = 'foto' AND dati->>'equity' IS NOT NULL AND ts <= %s"
                 + (" AND ts >= %s" if da else "") + " ORDER BY ts", (conto, adesso) + ((da,) if da else ()))]
    if not righe:
        return vuota
    inizio = da or righe[0]["ts"]
    larghezza = max((adesso - inizio).total_seconds() / max(punti, 1), 1.0)
    out, gruppo, prec, parte = [], [], None, None
    buco_gruppo = False

    def chiudi():
        out.extend({"ts": r["ts"].isoformat(), "equity": r["equity"], "aperto": r["aperto"], "limite": r["limite"],
                    "buco": buco_gruppo and k == 0} for k, r in enumerate(_scelti(gruppo)))

    for r in righe:
        salto = prec is not None and (r["ts"] - prec).total_seconds() > BUCO_S
        if gruppo and (salto or (r["ts"] - parte).total_seconds() >= larghezza):
            chiudi()
            gruppo, buco_gruppo = [], salto
        if not gruppo:
            parte = r["ts"]
        gruppo.append(r)
        prec = r["ts"]
    chiudi()
    return {**vuota, "foto": len(righe), "ultima": righe[-1]["ts"].isoformat(), "intervallo_s": round(larghezza),
            "con_limite": any(r["limite"] is not None for r in righe), "punti": out}


CT = ZoneInfo("America/Chicago")
LIMITE = 2000
SILENZIO_VPS_S = 300            # il battito arriva ogni 60 s, sempre: dopo 5 minuti senza righe il VPS non parla
BARRE_VECCHIE_H = 3             # le barre recenti partono ogni ora: dopo 3 ore a mercato aperto qualcosa non va


class ErroreBridge(Exception):
    pass


def url_bridge(u: str) -> str:
    """L'indirizzo del bridge; senza schema (`xxx.up.railway.app`, come lo copia Railway) vale https."""
    u = u.strip().rstrip("/")
    return u if "://" in u or not u else "https://" + u


def configurata() -> bool:
    return bool(os.environ.get("LAB_BRIDGE_URL") and os.environ.get("LAB_BRIDGE_TOKEN"))


class Bridge:
    """Il client del bridge con il token del Mac (urllib: nessuna dipendenza in più)."""

    def __init__(self, url: str | None = None, token: str | None = None, timeout: float = 20):
        self.url = url_bridge(url or os.environ.get("LAB_BRIDGE_URL") or "")
        self.token = token or os.environ.get("LAB_BRIDGE_TOKEN") or ""
        if not (self.url and self.token):
            raise ErroreBridge("bridge non configurato: LAB_BRIDGE_URL e LAB_BRIDGE_TOKEN")
        self.timeout = timeout
        self.regole_mandate: dict | None = None     # quello che c'è sul bridge, generato_il a parte
        self.archivio: str | None = None            # il nome del database del bridge (cambia se il volume si perde)

    def chiama(self, metodo: str, percorso: str, corpo: bytes | None = None) -> tuple[int, bytes]:
        req = urllib.request.Request(self.url + percorso, data=corpo, method=metodo,
                                     headers={"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return 404, b""
            raise ErroreBridge(f"{metodo} {percorso}: HTTP {e.code} {e.read()[:300].decode(errors='replace')}") from None
        except (urllib.error.URLError, OSError) as e:
            raise ErroreBridge(f"{metodo} {percorso}: {e}") from None

    def json(self, percorso: str):
        st, b = self.chiama("GET", percorso)
        return json.loads(b) if st == 200 else None


def manda_regole(conn: psycopg.Connection, br: Bridge) -> bool:
    """Carica regole.json sul bridge se il contenuto è cambiato (generato_il a parte). True se l'ha caricato."""
    r = regole(conn)
    if br.regole_mandate is None:
        sul_bridge = br.json("/regole")
        br.regole_mandate = {k: v for k, v in sul_bridge.items() if k != "generato_il"} if sul_bridge else {}
    if br.regole_mandate == r:
        return False
    corpo = r | {"generato_il": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")}
    br.chiama("PUT", "/regole", json.dumps(corpo, ensure_ascii=False, indent=1).encode())
    br.regole_mandate = r
    return True


def _leggi_riga(testo: str) -> tuple[str, dt.datetime, dict, bool]:
    """Una riga del diario: (tipo, ts, dati, cattiva). Una riga che non si legge entra come "cattiva"."""
    try:
        d = json.loads(testo)
        ts = dt.datetime.fromisoformat(d["ts"])
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=dt.timezone.utc)
        return str(d["tipo"]), ts, d, False
    except (ValueError, KeyError, TypeError):
        return "cattiva", dt.datetime.now(dt.timezone.utc), {"riga": testo[:2000]}, True


def importa(conn: psycopg.Connection, br: Bridge) -> dict:
    """Le righe del diario dopo l'ultima presa da questo archivio del bridge (`sentinella_cursore`). Si può
    rilanciare: (file, riga) non entra due volte, e chiedere `dopo=N` dice al bridge che fino a N il Lab ha tutto.
    Un archivio nuovo (il volume del bridge rifatto) si riprende da capo, e le regole si ricaricano."""
    nuove = cattive = 0
    if br.archivio is None:
        br.archivio = br.json("/diario?dopo=0&limite=1")["archivio"]
    while True:
        riga_c = conn.execute("SELECT seq FROM sentinella_cursore WHERE archivio = %s", (br.archivio,)).fetchone()
        dopo = riga_c[0] if riga_c else 0
        d = br.json(f"/diario?dopo={dopo}&limite={LIMITE}")
        if d["archivio"] != br.archivio:
            log.warning("sentinella: il bridge ha un archivio nuovo (%s, prima %s): riprendo da capo",
                        d["archivio"], br.archivio)
            br.archivio, br.regole_mandate = d["archivio"], None
            continue
        righe = d["righe"]
        if not righe:
            break
        with conn.transaction():
            for r in righe:
                tipo, ts, dati, cattiva = _leggi_riga(r["testo"])
                n = conn.execute("INSERT INTO sentinella_riga (file, riga, tipo, ts, account, conto, dati, seq) "
                                 "VALUES (%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                                 (r["file"], r["riga"], tipo, ts, dati.get("account"), dati.get("conto"),
                                  json.dumps(dati), r["seq"])).rowcount
                nuove += n
                cattive += cattiva and n
            conn.execute("INSERT INTO sentinella_cursore (archivio, seq) VALUES (%s, %s) ON CONFLICT (archivio) "
                         "DO UPDATE SET seq = excluded.seq, aggiornato = now()", (br.archivio, righe[-1]["seq"]))
        if len(righe) < LIMITE:
            break
    return {"nuove": nuove, "cattive": cattive}


_ULTIMO: dict = {}                  # l'ultimo giro del thread: per la spia del desk


def sincronizza(conn: psycopg.Connection, br: Bridge) -> dict:
    imp = importa(conn, br)                   # prima: se il bridge è rifatto, le regole vanno ricaricate subito
    return {"regole_mandate": manda_regole(conn, br), **imp}


def ciclo(pool, ferma: threading.Event, ogni_s: float = 15.0) -> None:
    """Il thread del Lab: regole e diario ogni 15 secondi, se il bridge è configurato."""
    if not configurata():
        return
    br = Bridge()
    while not ferma.is_set():
        ora = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
        try:
            with pool.connection() as c:
                _ULTIMO.update(ts=ora, esito=sincronizza(c, br), errore=None)
        except Exception as e:                     # il bridge giù o la rete del Mac non fermano il Lab
            if _ULTIMO.get("errore") is None:
                log.warning("sentinella: bridge non raggiunto: %s", e)
            _ULTIMO.update(ts=ora, errore=f"{type(e).__name__}: {e}")
        ferma.wait(ogni_s)


def globex_aperto(t: dt.datetime) -> bool:
    """Il Globex del CME: da domenica 17:00 a venerdì 16:00 di Chicago, con la pausa 16:00-17:00."""
    c = t.astimezone(CT)
    g, ora = c.weekday(), c.hour
    if g == 5 or (g == 6 and ora < 17) or (g == 4 and ora >= 16):
        return False
    return not (ora == 16)


def bridge_stato(adesso: dt.datetime | None = None) -> dict:
    """Per la spia del desk: il bridge risponde? il VPS parla? le barre arrivano? il Lab prende il diario?"""
    adesso = adesso or dt.datetime.now(dt.timezone.utc)
    if not configurata():
        return {"configurato": False, "problemi": [], "stato": None, "lab": None}
    problemi, st = [], None
    try:
        st = Bridge(timeout=5).json("/stato")
    except ErroreBridge as e:
        problemi.append(f"il bridge non risponde: {e}")
    if st:
        ultima = st["diario"].get("ultima_arrivata")
        if not ultima:
            problemi.append("dal VPS non è ancora arrivato niente")
        elif (adesso - dt.datetime.fromisoformat(ultima)).total_seconds() > SILENZIO_VPS_S:
            problemi.append(f"il VPS non manda righe dal {ultima}: sentinella ferma o VPS giù")
        if globex_aperto(adesso) and globex_aperto(adesso - dt.timedelta(hours=2)):
            for b in st.get("barre", []):
                eta = adesso - dt.datetime.fromisoformat(b["caricato_il"])
                if b["nome"].endswith("_recent.csv") and eta > dt.timedelta(hours=BARRE_VECCHIE_H):
                    problemi.append(f"{b['nome']}: ultimo arrivo {b['caricato_il']}, a mercato aperto")
    if _ULTIMO.get("errore"):
        problemi.append(f"il Lab non prende il diario: {_ULTIMO['errore']}")
    return {"configurato": True, "problemi": problemi, "stato": st, "lab": dict(_ULTIMO) or None}


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="lab.sentinella", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.parse_args(argv)
    with db.connetti() as c:
        db.migra(c)
        print(sincronizza(c, Bridge()))


if __name__ == "__main__":
    main()
