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

L'archivio di prima (multicharts/live) è stato importato il 02/12/2026 ed eliminato l'08/12/2026: l'import non c'è
più. Il conto 2026-10-26_lucidflex50k_dpb e i suoi 6 file sono nel Lab; l'archivio resta nella storia git di multicharts.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import logging
import re
from pathlib import Path
from typing import Literal

import psycopg
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from lab import catena, impostazioni, sentinella, trade_reali
from lab.strategie import Doppione, NonTrovata, Rifiutata

ESITI = ("aperto", "pass", "fail", "fail da confermare", "funded", "funded chiuso")
PASSATI = ("pass", "funded", "funded chiuso")
DECISI = ("pass", "fail", "fail da confermare", "funded", "funded chiuso")
CATENA = "conti"
log = logging.getLogger("lab.conti")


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
    prova: bool = Field(default=False, description="un conto di prova (demo): fuori dai totali e dai pass rate")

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
    elif c.payout_usd:
        raise Rifiutata("un conto live non ha payout: il payout è delle prop")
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


def _dal_saldo(conn: psycopg.Connection, c: dict) -> dict | None:
    """Per un conto live i numeri che la sentinella ha già (trade_reali.dal_saldo), accanto a quelli scritti a mano
    nel corpo, mai al loro posto: chi legge decide quale mostrare. Un errore qui non deve togliere il conto."""
    if c["destinazione"] != "live":
        return None
    try:
        return trade_reali.dal_saldo(conn, c["id"])
    except Exception:
        log.exception("conti: i numeri dal saldo di %s non si calcolano", c["id"])
        return None


def leggi(conn: psycopg.Connection, cid: str) -> dict:
    c = _conto(conn, cid)
    versioni = [{"n": n, "corpo": corpo, "nota": nota, "autore": a, "creata_il": t.isoformat()} for n, corpo, nota, a, t in
                conn.execute("SELECT n, corpo, nota, autore, creata_il FROM conto_versione WHERE conto = %s ORDER BY n",
                             (cid,))]
    files = [{"id": i, "nome": n, "tipo": t, "sha256": s, "byte": b, "autore": a, "caricato_il": q.isoformat()}
             for i, n, t, s, b, a, q in conn.execute(
                 "SELECT id, nome, tipo, sha256, length(dati), autore, caricato_il FROM conto_file WHERE conto = %s "
                 "ORDER BY id", (cid,))]
    return c | {"versione": versioni[-1], "versioni": versioni, "file": files} | (
        {"dal_saldo": _dal_saldo(conn, c)} if c["destinazione"] == "live" else {})


def _pnl(voce: dict) -> float:
    """Il P&L di un conto nei totali: quello scritto a mano; se manca, per un conto live quello dal saldo."""
    c = voce["versione"]["corpo"]
    if c["pnl_netto_usd"] is not None:
        return c["pnl_netto_usd"]
    return ((voce.get("dal_saldo") or {}).get("realizzato_usd") or 0) if voce.get("destinazione") == "live" else 0


def totali(voci: list[dict]) -> dict:
    """I totali dei conti veri: quelli di prova (demo) non contano. Il payout è delle prop: i conti live non lo hanno."""
    veri = [v for v in voci if not v["versione"]["corpo"].get("prova")]
    corpi = [v["versione"]["corpo"] for v in veri]
    decisi = [c for c in corpi if c["esito"] in DECISI]
    passati = [c for c in decisi if c["esito"] in PASSATI]
    costo = sum(c["costo_usd"] for c in corpi)
    attivazione = sum(c["attivazione_usd"] for c in corpi)
    payout = sum(v["versione"]["corpo"]["payout_usd"] for v in veri if v.get("destinazione") != "live")
    return {"conti": len(corpi), "aperti": sum(c["esito"] in ("aperto", "funded") for c in corpi),
            "decisi": len(decisi), "passati": len(passati),
            "pass_rate": round(100 * len(passati) / len(decisi), 1) if decisi else None,
            "costo_usd": round(costo, 2), "attivazione_usd": round(attivazione, 2), "payout_usd": round(payout, 2),
            "guadagno_usd": round(payout - costo - attivazione, 2),
            "pnl_netto_usd": round(sum(_pnl(v) for v in veri), 2)}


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
                    | {"file": len(x["file"]), "versioni": len(x["versioni"]), "dal_vivo": vivo.get(cid)}
                    | ({"dal_saldo": x["dal_saldo"]} if "dal_saldo" in x else {}))
    return {"conti": voci, "totali": totali(voci)}
