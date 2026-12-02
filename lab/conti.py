"""I conti prop e live nel Lab (02/12/2026): prendono il posto di multicharts/live/conti.csv e delle sue cartelle.

Un conto ha un id (come le cartelle di prima: `AAAA-MM-GG_prop_book`), una destinazione (prop o live) e un corpo
versionato: apertura, numeri e chiusura sono versioni nuove, l'ultima vale. I file (dashboard, ordini e log di
MultiCharts, il report del grafico, le note) stanno nel DB. Ogni scrittura è anche una voce della catena `conti`.

Gli esiti (dal README di multicharts/live):
    aperto               eval in corso (o conto live acceso)
    pass                 eval passata
    fail                 MLL o scadenza
    fail da confermare   i log dicono fail, manca la dashboard
    funded / funded chiuso   conto funded vivo / finito; payout_usd è il totale incassato
Un conto conta come pass se l'eval è stata passata, anche se poi il funded è morto. Il P&L di un'eval non sono
soldi: quelli guadagnati sono payout − costo − attivazione.

    python -m lab.conti [--prova]     importa multicharts/live (conti.csv e le cartelle); si può rilanciare
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import json
import re
from pathlib import Path
from typing import Literal

import psycopg
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from lab import catena, db, impostazioni, sentinella
from lab.strategie import Doppione, NonTrovata, Rifiutata

ESITI = ("aperto", "pass", "fail", "fail da confermare", "funded", "funded chiuso")
PASSATI = ("pass", "funded", "funded chiuso")
DECISI = ("pass", "fail", "fail da confermare", "funded", "funded chiuso")
CATENA = "conti"
LIVE = Path(__file__).resolve().parents[2] / "multicharts" / "live"
# le sigle del book nella colonna `book` di conti.csv: le versioni del Lab (una sigla sconosciuta ferma l'import)
SIGLE = {"DPB": "drift_pullback", "OBO": "overnight_bias_orb", "GAR": "gold_asian_range_pct1", "VB8": "vaultbreak_v8"}
AUTORE = "conti"


class VoceConto(BaseModel):
    model_config = ConfigDict(extra="forbid")
    slug: str
    micro: float = Field(gt=0)


class Corpo(BaseModel):
    """Il corpo di una versione del conto."""
    model_config = ConfigDict(extra="forbid")
    prop: str | None = Field(default=None, description="prop: la chiave di prop_eval")
    prop_eval_versione: int | None = Field(default=None, description="le regole della prop all'apertura")
    broker: str | None = Field(default=None, description="live: il broker")
    account_id: str | None = Field(default=None, description="il numero del conto sul broker (Rithmic)")
    book_versione: int | None = Field(default=None, description="il book del Lab con cui è stato aperto")
    strategie: list[VoceConto] = Field(min_length=1)
    acquisto: dt.date | None = None
    inizio: dt.date | None = None
    fine: dt.date | None = None
    esito: Literal["aperto", "pass", "fail", "fail da confermare", "funded", "funded chiuso"] = "aperto"
    costo_usd: float = Field(default=0.0, ge=0)
    attivazione_usd: float = Field(default=0.0, ge=0)
    trade: int | None = Field(default=None, ge=0)
    vinti: int | None = Field(default=None, ge=0)
    pnl_lordo_usd: float | None = None
    pnl_netto_usd: float | None = None
    payout_usd: float = Field(default=0.0, ge=0)
    picco_usd: float | None = Field(default=None, gt=0, description="il picco del trailing, se va corretto a mano "
                                    "(la sentinella parte da qui, o dal saldo iniziale)")
    nota: str = ""

    @model_validator(mode="after")
    def _coerente(self):
        if self.inizio and self.fine and self.fine < self.inizio:
            raise ValueError("fine prima di inizio")
        if self.trade is not None and self.vinti is not None and self.vinti > self.trade:
            raise ValueError("vinti più dei trade")
        if len({v.slug for v in self.strategie}) != len(self.strategie):
            raise ValueError("una versione compare una volta sola")
        return self


def _corpo(conn: psycopg.Connection, destinazione: str, corpo: dict) -> dict:
    try:
        c = Corpo.model_validate(corpo)
    except ValidationError as e:
        raise Rifiutata("conto: " + "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}"
                                              for x in e.errors(include_url=False))) from None
    if destinazione == "prop":
        pe = impostazioni.ultima(conn, "prop_eval")
        if not c.prop or pe is None or c.prop not in pe["corpo"]["programmi"]:
            raise Rifiutata(f"conto prop: la prop {c.prop!r} non è in prop_eval")
    elif c.prop:
        raise Rifiutata("un conto live non ha una prop")
    for v in c.strategie:
        if not conn.execute("SELECT 1 FROM strategia WHERE slug = %s", (v.slug,)).fetchone():
            raise Rifiutata(f"conto: {v.slug!r} non è una versione del Lab")
    return json.loads(c.model_dump_json())


def _ultima(conn: psycopg.Connection, cid: str) -> dict | None:
    r = conn.execute("SELECT n, corpo, nota, autore, creata_il FROM conto_versione WHERE conto = %s "
                     "ORDER BY n DESC LIMIT 1", (cid,)).fetchone()
    return None if r is None else {"n": r[0], "corpo": r[1], "nota": r[2], "autore": r[3], "creata_il": r[4].isoformat()}


def _conto(conn: psycopg.Connection, cid: str, blocca: bool = False) -> dict:
    r = conn.execute("SELECT id, destinazione, autore, creato_il FROM conto WHERE id = %s"
                     + (" FOR UPDATE" if blocca else ""), (cid,)).fetchone()
    if r is None:
        raise NonTrovata(f"nessun conto {cid!r}")
    return {"id": r[0], "destinazione": r[1], "autore": r[2], "creato_il": r[3].isoformat()}


# ---------------------------------------------------------------- scrittura

def apri(conn: psycopg.Connection, cid: str, destinazione: str, corpo: dict, nota: str, autore: str) -> dict:
    if destinazione not in ("prop", "live"):
        raise Rifiutata("la destinazione è prop o live")
    if not (nota or "").strip():
        raise Rifiutata("serve una nota")
    if not re.match(r"^[a-z0-9][a-z0-9_-]*$", cid or ""):
        raise Rifiutata(f"id {cid!r}: minuscole, cifre, _ e -, come AAAA-MM-GG_prop_book")
    with conn.transaction():
        if conn.execute("SELECT 1 FROM conto WHERE id = %s", (cid,)).fetchone():
            raise Doppione(f"il conto {cid} esiste già")
        norm = _corpo(conn, destinazione, corpo)
        conn.execute("INSERT INTO conto (id, destinazione, autore) VALUES (%s,%s,%s)", (cid, destinazione, autore))
        conn.execute("INSERT INTO conto_versione (conto, n, corpo, nota, autore) VALUES (%s,1,%s,%s,%s)",
                     (cid, json.dumps(norm), nota.strip(), autore))
        catena.aggiungi(conn, CATENA, "conto", {"conto": cid, "destinazione": destinazione, "n": 1,
                                                "esito": norm["esito"], "nota": nota.strip(), "autore": autore})
    return leggi(conn, cid)


def aggiorna(conn: psycopg.Connection, cid: str, corpo: dict, nota: str, autore: str, base_n: int) -> dict:
    """Una versione nuova del corpo (numeri, chiusura, esito). base_n: la versione che si è modificata."""
    if not (nota or "").strip():
        raise Rifiutata("serve una nota: cosa cambia")
    with conn.transaction():
        c = _conto(conn, cid, blocca=True)
        u = _ultima(conn, cid)
        if base_n != u["n"]:
            raise Doppione(f"hai modificato la v{base_n} del conto, ma l'ultima è la v{u['n']}: rileggilo")
        norm = _corpo(conn, c["destinazione"], corpo)
        if norm == u["corpo"]:
            raise Doppione(f"il conto è uguale alla v{u['n']}")
        conn.execute("INSERT INTO conto_versione (conto, n, corpo, nota, autore) VALUES (%s,%s,%s,%s,%s)",
                     (cid, u["n"] + 1, json.dumps(norm), nota.strip(), autore))
        catena.aggiungi(conn, CATENA, "conto", {"conto": cid, "destinazione": c["destinazione"], "n": u["n"] + 1,
                                                "esito": norm["esito"], "nota": nota.strip(), "autore": autore})
    return leggi(conn, cid)


def _tipo(nome: str) -> str:
    n = nome.lower()
    for k, t in (("dashboard", "dashboard"), ("ordini", "ordini"), ("orders", "ordini"), ("log", "log"),
                 ("report", "report"), ("note", "note")):
        if k in n:
            return t
    return "altro"


def carica_file(conn: psycopg.Connection, cid: str, nome: str, dati: bytes, autore: str) -> dict:
    nome = Path(nome).name
    if not nome or not dati:
        raise Rifiutata("file vuoto o senza nome")
    sha = hashlib.sha256(dati).hexdigest()
    with conn.transaction():
        _conto(conn, cid, blocca=True)
        if conn.execute("SELECT 1 FROM conto_file WHERE conto = %s AND sha256 = %s", (cid, sha)).fetchone():
            raise Doppione(f"{nome}: lo stesso file è già nel conto {cid}")
        (fid,) = conn.execute("INSERT INTO conto_file (conto, nome, tipo, sha256, dati, autore) "
                              "VALUES (%s,%s,%s,%s,%s,%s) RETURNING id",
                              (cid, nome, _tipo(nome), sha, dati, autore)).fetchone()
        catena.aggiungi(conn, CATENA, "conto_file", {"conto": cid, "file_id": fid, "nome": nome, "sha256": sha,
                                                     "autore": autore})
    return {"id": fid, "nome": nome, "tipo": _tipo(nome), "sha256": sha, "byte": len(dati)}


# ---------------------------------------------------------------- lettura

def file(conn: psycopg.Connection, cid: str, fid: int) -> tuple[str, bytes]:
    r = conn.execute("SELECT nome, dati FROM conto_file WHERE conto = %s AND id = %s", (cid, fid)).fetchone()
    if r is None:
        raise NonTrovata(f"nessun file {fid} nel conto {cid}")
    return r[0], bytes(r[1])


def leggi(conn: psycopg.Connection, cid: str) -> dict:
    c = _conto(conn, cid)
    versioni = [{"n": n, "corpo": corpo, "nota": nota, "autore": a, "creata_il": t.isoformat()} for n, corpo, nota, a, t in
                conn.execute("SELECT n, corpo, nota, autore, creata_il FROM conto_versione WHERE conto = %s ORDER BY n",
                             (cid,))]
    files = [{"id": i, "nome": n, "tipo": t, "sha256": s, "byte": b, "autore": a, "caricato_il": q.isoformat()}
             for i, n, t, s, b, a, q in conn.execute(
                 "SELECT id, nome, tipo, sha256, length(dati), autore, caricato_il FROM conto_file WHERE conto = %s "
                 "ORDER BY id", (cid,))]
    return c | {"versione": versioni[-1], "versioni": versioni, "file": files}


def totali(voci: list[dict]) -> dict:
    corpi = [v["versione"]["corpo"] for v in voci]
    decisi = [c for c in corpi if c["esito"] in DECISI]
    passati = [c for c in decisi if c["esito"] in PASSATI]
    costo = sum(c["costo_usd"] for c in corpi)
    attivazione = sum(c["attivazione_usd"] for c in corpi)
    payout = sum(c["payout_usd"] for c in corpi)
    return {"conti": len(corpi), "aperti": sum(c["esito"] in ("aperto", "funded") for c in corpi),
            "decisi": len(decisi), "passati": len(passati),
            "pass_rate": round(100 * len(passati) / len(decisi), 1) if decisi else None,
            "costo_usd": round(costo, 2), "attivazione_usd": round(attivazione, 2), "payout_usd": round(payout, 2),
            "guadagno_usd": round(payout - costo - attivazione, 2),
            "pnl_netto_usd": round(sum(c["pnl_netto_usd"] or 0 for c in corpi), 2)}


def elenco(conn: psycopg.Connection, destinazione: str | None = None) -> dict:
    if destinazione not in (None, "prop", "live"):
        raise NonTrovata("la destinazione è prop o live")
    ids = [r[0] for r in conn.execute("SELECT id FROM conto" + (" WHERE destinazione = %s" if destinazione else "")
                                      + " ORDER BY id DESC", (destinazione,) if destinazione else ())]
    vivo = sentinella.dal_vivo(conn)
    voci = []
    for cid in ids:
        x = leggi(conn, cid)
        voci.append({k: x[k] for k in ("id", "destinazione", "autore", "creato_il", "versione")}
                    | {"file": len(x["file"]), "versioni": len(x["versioni"]), "dal_vivo": vivo.get(cid)})
    return {"conti": voci, "totali": totali(voci)}


# ---------------------------------------------------------------- l'import di multicharts/live

def _num(x: str) -> float | None:
    x = (x or "").strip()
    return float(x) if x else None


def piano(cartella: Path = LIVE) -> list[dict]:
    """Le righe di conti.csv come conti del Lab, con i file della loro cartella."""
    righe = list(csv.DictReader((cartella / "conti.csv").open(encoding="utf8")))
    out = []
    for r in righe:
        sigle = [s.strip() for s in r["book"].replace("+", ",").split(",") if s.strip()]
        if fuori := [s for s in sigle if s not in SIGLE]:
            raise SystemExit(f"{r['conto']}: sigle del book sconosciute {fuori}: aggiungile a lab.conti.SIGLE")
        micro = float(r["micro"]) if r.get("micro") else 1.0
        corpo = {"prop": r["sezione_ini"], "strategie": [{"slug": SIGLE[s], "micro": micro} for s in sigle],
                 "acquisto": r["acquisto"] or None, "inizio": r["inizio"] or None, "fine": r["fine"] or None,
                 "esito": r["esito"], "costo_usd": _num(r["costo_usd"]) or 0.0,
                 "attivazione_usd": _num(r["attivazione_usd"]) or 0.0,
                 "trade": int(r["trade"]) if r["trade"] else None, "vinti": int(r["vinti"]) if r["vinti"] else None,
                 "pnl_lordo_usd": _num(r["pnl_lordo_usd"]), "pnl_netto_usd": _num(r["pnl_netto_usd"]),
                 "payout_usd": _num(r["payout_usd"]) or 0.0, "nota": r["nota"]}
        d = cartella / r["conto"]
        files = sorted(f for f in d.iterdir() if f.is_file() and not f.name.startswith(".")) if d.is_dir() else []
        out.append({"id": r["conto"], "corpo": corpo, "file": files, "nome_prop": r["prop"]})
    return out


def importa(conn: psycopg.Connection, pl: list[dict]) -> list[str]:
    righe = []
    pe = impostazioni.ultima(conn, "prop_eval")
    for p in pl:
        if conn.execute("SELECT 1 FROM conto WHERE id = %s", (p["id"],)).fetchone():
            righe.append(f"{p['id']}: già nel Lab, saltato")
            continue
        corpo = p["corpo"] | {"prop_eval_versione": pe["versione"] if pe else None}
        apri(conn, p["id"], "prop", corpo, f"importato da multicharts/live/conti.csv ({p['nome_prop']})", AUTORE)
        for f in p["file"]:
            carica_file(conn, p["id"], f.name, f.read_bytes(), AUTORE)
        righe.append(f"{p['id']}: importato, {len(p['file'])} file")
    return righe


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="lab.conti", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--prova", action="store_true", help="stampa il piano e non scrive niente")
    ap.add_argument("--cartella", type=Path, default=LIVE)
    a = ap.parse_args(argv)
    pl = piano(a.cartella)
    for p in pl:
        print(f"{p['id']}: {p['corpo']['prop']} · {p['corpo']['esito']} · "
              + ", ".join(f"{v['slug']} {v['micro']:g}" for v in p["corpo"]["strategie"])
              + f" · {len(p['file'])} file")
    if a.prova:
        return
    with db.connetti() as c:
        db.migra(c)
        for riga in importa(c, pl):
            print(riga)


if __name__ == "__main__":
    main()
