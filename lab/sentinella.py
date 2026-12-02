"""Il Lab e la sentinella dei conti (live-sentinel, 02/12/2026). Il Lab comanda e la sentinella esegue:
- il Lab scrive `regole.json` (quali conti guardare, con quali regole della prop) nella cartella che Syncthing
  porta al VPS (`<LAB_SENTINELLA>/dal_lab/`), solo quando cambia;
- il Lab importa il diario che la sentinella scrive sul VPS e Syncthing porta qui (`<LAB_SENTINELLA>/verso_mac/`):
  foto dei conti, avvisi, battiti, una riga del diario per riga di `sentinella_riga`;
- i conti mostrano il dato dal vivo: l'ultima foto, la distanza dal MLL, gli avvisi.

Nel container il thread `ciclo` lo fa ogni 15 secondi se `LAB_SENTINELLA` è impostata. A mano:
    python -m lab.sentinella --cartella ~/live-sentinel-sync
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import os
import threading
from pathlib import Path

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


def scrivi_regole(conn: psycopg.Connection, cartella: Path) -> bool:
    """Scrive dal_lab/regole.json se il contenuto è cambiato (generato_il a parte). True se l'ha scritto."""
    r = regole(conn)
    f = Path(cartella) / "dal_lab" / "regole.json"
    if f.exists():
        try:
            prima = json.loads(f.read_text(encoding="utf-8"))
            if {k: v for k, v in prima.items() if k != "generato_il"} == r:
                return False
        except (OSError, json.JSONDecodeError):
            pass
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(r | {"generato_il": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")},
                              ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(f)
    return True


def importa_diario(conn: psycopg.Connection, cartella: Path) -> dict:
    """Le righe nuove del diario (solo righe complete). Si può rilanciare: ogni file riparte dall'ultima riga
    importata."""
    base = Path(cartella) / "verso_mac"
    nuove = cattive = 0
    if not base.exists():
        return {"nuove": 0, "cattive": 0}
    fatte = dict(conn.execute("SELECT file, max(riga) FROM sentinella_riga GROUP BY file").fetchall())
    for f in sorted(base.rglob("*.jsonl")):
        rel = f.relative_to(base).as_posix()
        testo = f.read_text(encoding="utf-8", errors="replace")
        righe = testo.split("\n")[:-1]                    # l'ultima, senza a capo, è a metà o vuota
        da = fatte.get(rel, 0)
        if len(righe) <= da:
            continue
        with conn.transaction():
            for n, riga in enumerate(righe[da:], start=da + 1):
                try:
                    d = json.loads(riga)
                    ts = dt.datetime.fromisoformat(d["ts"])
                    if ts.tzinfo is None:
                        ts = ts.replace(tzinfo=dt.timezone.utc)
                    tipo = str(d["tipo"])
                except (ValueError, KeyError, TypeError):
                    d, ts, tipo = {"riga": riga[:2000]}, dt.datetime.now(dt.timezone.utc), "cattiva"
                    cattive += 1
                conn.execute("INSERT INTO sentinella_riga (file, riga, tipo, ts, account, conto, dati) "
                             "VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                             (rel, n, tipo, ts, d.get("account"), d.get("conto"), json.dumps(d)))
                nuove += 1
    return {"nuove": nuove, "cattive": cattive}


def stato(conn: psycopg.Connection, avvisi: int = 20) -> dict:
    """L'ultimo battito, gli avvisi recenti e l'ultima foto di ogni conto."""
    b = conn.execute("SELECT ts, dati FROM sentinella_riga WHERE tipo = 'battito' ORDER BY ts DESC LIMIT 1").fetchone()
    av = conn.execute("SELECT ts, dati FROM sentinella_riga WHERE tipo = 'avviso' ORDER BY ts DESC LIMIT %s",
                      (avvisi,)).fetchall()
    return {"configurata": bool(os.environ.get("LAB_SENTINELLA")),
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


def sincronizza(conn: psycopg.Connection, cartella: Path) -> dict:
    return {"regole_scritte": scrivi_regole(conn, cartella), **importa_diario(conn, cartella)}


def ciclo(pool, ferma: threading.Event, ogni_s: float = 15.0) -> None:
    """Il thread del Lab: regole e diario ogni 15 secondi, se LAB_SENTINELLA è impostata."""
    cartella = os.environ.get("LAB_SENTINELLA")
    if not cartella:
        return
    while not ferma.is_set():
        try:
            with pool.connection() as c:
                sincronizza(c, Path(cartella))
        except Exception:                          # una cartella a metà sincronizzazione non ferma il Lab
            log.exception("sentinella: sincronizzazione fallita")
        ferma.wait(ogni_s)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="lab.sentinella", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cartella", type=Path, default=os.environ.get("LAB_SENTINELLA"))
    a = ap.parse_args(argv)
    if not a.cartella:
        raise SystemExit("serve --cartella (o LAB_SENTINELLA)")
    with db.connetti() as c:
        db.migra(c)
        print(sincronizza(c, a.cartella.expanduser()))


if __name__ == "__main__":
    main()
