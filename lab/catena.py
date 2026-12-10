"""La catena degli eventi: ogni voce porta l'hash di quella prima.

È research-engine/src/ricerca/registry.py portato su Postgres, con la stessa regola di hash:
una voce importata dal file .jsonl ha lo stesso hash nel DB, e una voce scritta qui si
verificherebbe anche con Registry.verify().

    voce = {"seq", "ts", "kind", "prev", ...corpo}
    hash = sha256(JSON canonico della voce senza "hash": chiavi in ordine, separatori "," e ":")

La tabella è append-only (trigger in migrazioni/001_eventi.sql). `verifica` rifà comunque i
conti da `raw`: un trigger si può spegnere, una catena rotta si vede lo stesso.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone

import psycopg

GENESIS = "0" * 64
CATENE = ("registro", "prova", "storico", "conti", "paperlab")   # storico: lab.py; conti: i conti (lab/conti.py); paperlab: generazioni e proposte (lab/paperlab.py)
RISERVATE = {"seq", "ts", "kind", "prev", "hash"}
_LOCK_BASE = 7_361_100


class CatenaRotta(Exception):
    pass


def entry_hash(body: dict) -> str:
    """Identica a ricerca.registry.entry_hash."""
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def idea_di(voce: dict) -> str | None:
    """L'idea a cui si riferisce una voce: `idea`, oppure l'id della spec delle voci della fabbrica."""
    return voce.get("idea") or (voce.get("spec") or {}).get("id")


def controlla(voci: list[dict]) -> None:
    """Controlla una catena in memoria, nell'ordine dato. Solleva CatenaRotta alla prima voce sbagliata."""
    prev = GENESIS
    for i, v in enumerate(voci):
        corpo = {k: x for k, x in v.items() if k != "hash"}
        if v.get("seq") != i:
            raise CatenaRotta(f"la voce {i} ha seq {v.get('seq')!r}: manca una voce o l'ordine è cambiato")
        if v.get("prev") != prev:
            raise CatenaRotta(f"la voce {i} non segue la {i - 1}: una riga è stata tolta, spostata o modificata")
        if entry_hash(corpo) != v.get("hash"):
            raise CatenaRotta(f"la voce {i} è stata modificata dopo essere stata scritta")
        prev = v["hash"]


def _lock(conn: psycopg.Connection, catena: str) -> None:
    """Un lock per catena, fino alla fine della transazione: due scritture non si accavallano."""
    conn.execute("SELECT pg_advisory_xact_lock(%s)", (_LOCK_BASE + CATENE.index(catena),))


def _catena_valida(catena: str) -> None:
    if catena not in CATENE:
        raise ValueError(f"la catena è una di {CATENE}, non {catena!r}")


def righe(conn: psycopg.Connection, catena: str) -> list[tuple]:
    _catena_valida(catena)
    return conn.execute("SELECT seq, kind, idea, prev, hash, raw, ts, importato FROM evento "
                        "WHERE catena = %s ORDER BY seq", (catena,)).fetchall()


def voci(conn: psycopg.Connection, catena: str) -> list[dict]:
    return [json.loads(r[5]) for r in righe(conn, catena)]


def verifica(conn: psycopg.Connection, catena: str) -> dict:
    """Rifà i conti di tutta la catena dal `raw`, e controlla che le colonne coincidano col `raw`."""
    rr = righe(conn, catena)
    try:
        vv = []
        for seq, kind, idea, prev, h, raw, ts, _ in rr:
            v = json.loads(raw)
            if (v.get("seq"), v.get("kind"), v.get("prev"), v.get("hash"), idea_di(v)) != (seq, kind, prev, h, idea):
                raise CatenaRotta(f"la voce {seq}: le colonne non coincidono con la voce scritta")
            if datetime.fromisoformat(v["ts"]) != ts:
                raise CatenaRotta(f"la voce {seq}: l'ora non coincide con la voce scritta")
            vv.append(v)
        controlla(vv)
    except CatenaRotta as e:
        return {"catena": catena, "voci": len(rr), "ok": False, "errore": str(e)}
    return {"catena": catena, "voci": len(rr), "ok": True, "errore": None,
            "ultimo_hash": rr[-1][4] if rr else GENESIS}


def _inserisci(conn: psycopg.Connection, catena: str, v: dict, importato: bool) -> None:
    conn.execute(
        "INSERT INTO evento (catena, seq, ts, kind, idea, prev, hash, raw, importato) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
        (catena, v["seq"], datetime.fromisoformat(v["ts"]), v["kind"], idea_di(v), v["prev"], v["hash"],
         json.dumps(v, sort_keys=True), importato))


def aggiungi(conn: psycopg.Connection, catena: str, kind: str, corpo: dict) -> dict:
    """Allunga la catena di una voce. Mai su una catena rotta, come Registry._append."""
    _catena_valida(catena)
    if RISERVATE & corpo.keys():
        raise ValueError(f"campi riservati nel corpo: {sorted(RISERVATE & corpo.keys())}")
    with conn.transaction():
        _lock(conn, catena)
        stato = verifica(conn, catena)
        if not stato["ok"]:
            raise CatenaRotta(f"catena {catena} rotta, non si allunga: {stato['errore']}")
        voce = {"seq": stato["voci"], "ts": datetime.now(timezone.utc).isoformat(), "kind": kind,
                "prev": stato["ultimo_hash"], **corpo}
        voce["hash"] = entry_hash(voce)
        _inserisci(conn, catena, voce, importato=False)
    return voce


def importa(conn: psycopg.Connection, catena: str, file_voci: list[dict]) -> dict:
    """Porta nel DB una catena del registro su file. Si può rilanciare: le voci già presenti
    devono essere identiche, si aggiungono solo quelle nuove in coda."""
    _catena_valida(catena)
    controlla(file_voci)
    with conn.transaction():
        _lock(conn, catena)
        stato = verifica(conn, catena)
        if not stato["ok"]:
            raise CatenaRotta(f"catena {catena} rotta nel DB: {stato['errore']}")
        nel_db = voci(conn, catena)
        if len(nel_db) > len(file_voci):
            raise CatenaRotta(f"il DB ha {len(nel_db)} voci in {catena}, il file {len(file_voci)}: "
                              "il DB è avanti, il file non è più la fonte")
        for i, v in enumerate(nel_db):
            if v["hash"] != file_voci[i]["hash"]:
                raise CatenaRotta(f"la voce {i} del file è diversa da quella nel DB")
        nuove = file_voci[len(nel_db):]
        for v in nuove:
            _inserisci(conn, catena, v, importato=True)
    return {"catena": catena, "gia_presenti": len(nel_db), "importate": len(nuove)}
